-- ============================================================================
-- QUY TRÌNH SQL ETL: NẠP DỮ LIỆU TỪ STAGING VÀO KHO DỮ LIỆU GALAXY-SNOWFLAKE
-- Database: DW_TrafficAccident
-- Thứ tự nạp: Snowflake Root Dims -> Snowflake Child Dims -> Shared Dims -> 5 Fact Tables
-- ============================================================================

USE DW_TrafficAccident;

-- ----------------------------------------------------------------------------
-- BƯỚC 1: NẠP NHÁNH SNOWFLAKE ĐỊA LÝ (DimState -> DimCounty -> DimCity -> DimLocation)
-- ----------------------------------------------------------------------------
INSERT INTO DimState (StateCode, StateName, Country, TimezoneRegion)
SELECT
    State AS StateCode,
    CASE State
        WHEN 'CA' THEN 'California'
        WHEN 'OH' THEN 'Ohio'
        WHEN 'WV' THEN 'West Virginia'
        ELSE State
    END AS StateName,
    MAX(Country) AS Country,
    MAX(Timezone) AS TimezoneRegion
FROM StgAccident
GROUP BY State;

INSERT INTO DimCounty (CountyName, StateKey)
SELECT DISTINCT
    s.County,
    st.StateKey
FROM StgAccident s
JOIN DimState st ON st.StateCode = s.State;

INSERT INTO DimCity (CityName, CountyKey)
SELECT DISTINCT
    s.City,
    co.CountyKey
FROM StgAccident s
JOIN DimState st ON st.StateCode = s.State
JOIN DimCounty co ON co.CountyName = s.County AND co.StateKey = st.StateKey;

INSERT INTO DimLocation (Street, RoadCategory, Zipcode, AirportCode, CityKey)
SELECT
    s.Street,
    MAX(s.Road_Category) AS RoadCategory,
    s.Zipcode,
    s.Airport_Code,
    ci.CityKey
FROM StgAccident s
JOIN DimState st ON st.StateCode = s.State
JOIN DimCounty co ON co.CountyName = s.County AND co.StateKey = st.StateKey
JOIN DimCity ci ON ci.CityName = s.City AND ci.CountyKey = co.CountyKey
GROUP BY ci.CityKey, s.Street, s.Zipcode, s.Airport_Code;

-- ----------------------------------------------------------------------------
-- BƯỚC 2: NẠP NHÁNH SNOWFLAKE THỜI TIẾT (DimWeatherGroup -> DimWeather)
-- ----------------------------------------------------------------------------
INSERT INTO DimWeatherGroup (WeatherGroupName, RiskLevel, GroupDescription)
SELECT DISTINCT
    Weather_Group,
    CASE Weather_Group
        WHEN 'Storm / Windy' THEN 'Rất cao (Very High)'
        WHEN 'Snow / Ice' THEN 'Rất cao (Very High)'
        WHEN 'Fog / Haze / Mist' THEN 'Cao (High)'
        WHEN 'Rain / Drizzle' THEN 'Trung bình - Cao (Medium-High)'
        WHEN 'Cloudy / Overcast' THEN 'Trung bình (Moderate)'
        WHEN 'Clear / Fair' THEN 'Thấp - Cơ sở (Baseline)'
        ELSE 'Chưa xác định (Unknown)'
    END AS RiskLevel,
    CASE Weather_Group
        WHEN 'Storm / Windy' THEN 'Giông bão, gió giật mạnh gây mất lái và giảm ổn định phương tiện'
        WHEN 'Snow / Ice' THEN 'Tuyết rơi, băng giá làm trơn trượt mặt đường nghiêm trọng'
        WHEN 'Fog / Haze / Mist' THEN 'Sương mù, khói bụi làm suy giảm tầm nhìn xa'
        WHEN 'Rain / Drizzle' THEN 'Mưa rào, mưa phùn làm ướt mặt đường và tăng quãng đường phanh'
        WHEN 'Cloudy / Overcast' THEN 'Trời nhiều mây, âm u'
        WHEN 'Clear / Fair' THEN 'Thời tiết quang đãng, khô ráo'
        ELSE 'Không có bản ghi khí tượng tại thời điểm ghi nhận'
    END AS GroupDescription
FROM StgAccident;

INSERT INTO DimWeather (WeatherCondition, TempLevel, HumidityLevel, WindLevel, PrecipLevel, WeatherGroupKey)
SELECT
    s.Weather_Condition,
    s.Temp_Level,
    s.Humidity_Level,
    s.Wind_Level,
    s.Precip_Level,
    MAX(wg.WeatherGroupKey) AS WeatherGroupKey
FROM StgAccident s
JOIN DimWeatherGroup wg ON wg.WeatherGroupName = s.Weather_Group
GROUP BY s.Weather_Condition, s.Temp_Level, s.Humidity_Level, s.Wind_Level, s.Precip_Level;

-- ----------------------------------------------------------------------------
-- BƯỚC 3: NẠP CÁC BẢNG CHIỀU DÙNG CHUNG (CONFORMED DIMENSIONS)
-- ----------------------------------------------------------------------------

-- 3.1. DimDate
INSERT INTO DimDate (
    DateKey, FullDate, DayNumber, MonthNumber, MonthName,
    QuarterNumber, QuarterName, YearNumber, DayOfWeekNumber, DayOfWeekName, IsWeekend
)
SELECT
    YEAR(d.FullDate) * 10000 + MONTH(d.FullDate) * 100 + DAY(d.FullDate) AS DateKey,
    d.FullDate,
    DAY(d.FullDate) AS DayNumber,
    MONTH(d.FullDate) AS MonthNumber,
    MONTHNAME(d.FullDate) AS MonthName,
    QUARTER(d.FullDate) AS QuarterNumber,
    CONCAT('Q', QUARTER(d.FullDate)) AS QuarterName,
    YEAR(d.FullDate) AS YearNumber,
    WEEKDAY(d.FullDate) + 1 AS DayOfWeekNumber,
    CASE WEEKDAY(d.FullDate)
        WHEN 0 THEN 'Thứ Hai'
        WHEN 1 THEN 'Thứ Ba'
        WHEN 2 THEN 'Thứ Tư'
        WHEN 3 THEN 'Thứ Năm'
        WHEN 4 THEN 'Thứ Sáu'
        WHEN 5 THEN 'Thứ Bảy'
        ELSE 'Chủ Nhật'
    END AS DayOfWeekName,
    CASE WHEN WEEKDAY(d.FullDate) >= 5 THEN 1 ELSE 0 END AS IsWeekend
FROM (
    SELECT DISTINCT DATE(Start_Time) AS FullDate
    FROM StgAccident
    WHERE Start_Time IS NOT NULL
) d;

-- 3.2. DimTime (Đảm bảo có đủ 24 mốc giờ tròn HH00 và toàn bộ mốc HHMM phát sinh)
INSERT INTO DimTime (TimeKey, HourNumber, MinuteNumber, PeriodOfDay, IsRushHourWindow)
SELECT
    h.hr * 100 AS TimeKey,
    h.hr AS HourNumber,
    0 AS MinuteNumber,
    CASE
        WHEN h.hr < 6 THEN 'Rạng sáng (00-05h)'
        WHEN h.hr < 12 THEN 'Buổi sáng (06-11h)'
        WHEN h.hr < 18 THEN 'Buổi chiều (12-17h)'
        ELSE 'Buổi tối (18-23h)'
    END AS PeriodOfDay,
    CASE WHEN (h.hr BETWEEN 7 AND 9) OR (h.hr BETWEEN 16 AND 18) THEN 1 ELSE 0 END AS IsRushHourWindow
FROM (
    SELECT 0 AS hr UNION ALL SELECT 1 UNION ALL SELECT 2 UNION ALL SELECT 3
    UNION ALL SELECT 4 UNION ALL SELECT 5 UNION ALL SELECT 6 UNION ALL SELECT 7
    UNION ALL SELECT 8 UNION ALL SELECT 9 UNION ALL SELECT 10 UNION ALL SELECT 11
    UNION ALL SELECT 12 UNION ALL SELECT 13 UNION ALL SELECT 14 UNION ALL SELECT 15
    UNION ALL SELECT 16 UNION ALL SELECT 17 UNION ALL SELECT 18 UNION ALL SELECT 19
    UNION ALL SELECT 20 UNION ALL SELECT 21 UNION ALL SELECT 22 UNION ALL SELECT 23
) h;

INSERT IGNORE INTO DimTime (TimeKey, HourNumber, MinuteNumber, PeriodOfDay, IsRushHourWindow)
SELECT DISTINCT
    HOUR(Start_Time) * 100 + MINUTE(Start_Time) AS TimeKey,
    HOUR(Start_Time) AS HourNumber,
    MINUTE(Start_Time) AS MinuteNumber,
    CASE
        WHEN HOUR(Start_Time) < 6 THEN 'Rạng sáng (00-05h)'
        WHEN HOUR(Start_Time) < 12 THEN 'Buổi sáng (06-11h)'
        WHEN HOUR(Start_Time) < 18 THEN 'Buổi chiều (12-17h)'
        ELSE 'Buổi tối (18-23h)'
    END AS PeriodOfDay,
    CASE WHEN (HOUR(Start_Time) BETWEEN 7 AND 9) OR (HOUR(Start_Time) BETWEEN 16 AND 18) THEN 1 ELSE 0 END AS IsRushHourWindow
FROM StgAccident
WHERE Start_Time IS NOT NULL;

-- 3.3. DimRoadFeature
INSERT INTO DimRoadFeature (
    Amenity, Bump, Crossing, Give_Way, Junction, No_Exit,
    Railway, Roundabout, Station, Stop, Traffic_Calming, Traffic_Signal, Turning_Loop,
    FeatureCount, PrimaryFeature
)
SELECT DISTINCT
    Amenity, Bump, Crossing, Give_Way, Junction, No_Exit,
    Railway, Roundabout, Station, Stop, Traffic_Calming, Traffic_Signal, Turning_Loop,
    (Amenity + Bump + Crossing + Give_Way + Junction + No_Exit +
     Railway + Roundabout + Station + Stop + Traffic_Calming + Traffic_Signal + Turning_Loop) AS FeatureCount,
    CASE
        WHEN Junction = 1 AND Traffic_Signal = 1 THEN 'Giao lộ có đèn tín hiệu'
        WHEN Junction = 1 THEN 'Nút giao / Giao lộ (Junction)'
        WHEN Traffic_Signal = 1 THEN 'Đèn tín hiệu (Traffic Signal)'
        WHEN Crossing = 1 THEN 'Vạch sang đường (Crossing)'
        WHEN Stop = 1 THEN 'Biển báo dừng (Stop Sign)'
        WHEN Railway = 1 THEN 'Giao cắt đường sắt (Railway)'
        WHEN Roundabout = 1 THEN 'Vòng xuyến (Roundabout)'
        WHEN Bump = 1 OR Traffic_Calming = 1 THEN 'Gờ giảm tốc (Traffic Calming)'
        WHEN Station = 1 OR Amenity = 1 THEN 'Khu vực trạm dừng / Tiện ích'
        WHEN Give_Way = 1 OR No_Exit = 1 THEN 'Đường nhường / Đường cụt'
        ELSE 'Đoạn đường thông thường'
    END AS PrimaryFeature
FROM StgAccident;

-- 3.4. DimEnvironment
INSERT INTO DimEnvironment (
    SunriseSunset, CivilTwilight, NauticalTwilight, AstronomicalTwilight, VisibilityLevel
)
SELECT DISTINCT
    Sunrise_Sunset, Civil_Twilight, Nautical_Twilight, Astronomical_Twilight, Visibility_Level
FROM StgAccident;

-- 3.5. DimSeverity
INSERT INTO DimSeverity (SeverityValue, SeverityLabel, ImpactLevel, SeverityDescription)
SELECT DISTINCT
    Severity,
    CONCAT('Mức độ ', Severity) AS SeverityLabel,
    CASE Severity
        WHEN 1 THEN 'Nhẹ (Minor)'
        WHEN 2 THEN 'Trung bình (Moderate)'
        WHEN 3 THEN 'Nghiêm trọng (Serious)'
        WHEN 4 THEN 'Rất nghiêm trọng (Severe)'
        ELSE 'Chưa xác định'
    END AS ImpactLevel,
    CASE Severity
        WHEN 1 THEN 'Ảnh hưởng rất nhỏ đến lưu thông, giải tỏa nhanh'
        WHEN 2 THEN 'Ảnh hưởng vừa phải đến dòng giao thông cục bộ'
        WHEN 3 THEN 'Gây ùn tắc đáng kể trên trục đường chính / cao tốc'
        WHEN 4 THEN 'Sự cố đặc biệt nghiêm trọng, phong tỏa làn đường kéo dài'
        ELSE 'Chưa phân loại'
    END AS SeverityDescription
FROM StgAccident
ORDER BY Severity;

-- 3.6. DimSource
INSERT INTO DimSource (SourceCode, SourceDescription)
SELECT DISTINCT
    Source,
    CASE Source
        WHEN 'Source2' THEN 'Hệ thống cảm biến giao thông & MapQuest Traffic API'
        WHEN 'Source3' THEN 'Hệ thống Bing Traffic & báo cáo điều hành DOT bang'
        ELSE CONCAT('Nguồn thu thập dữ liệu ', Source)
    END AS SourceDescription
FROM StgAccident;

-- ----------------------------------------------------------------------------
-- BƯỚC 4: NẠP BẢNG FACT CHÍNH (FactAccident — 1 dòng = 1 sự kiện tai nạn)
-- ----------------------------------------------------------------------------
INSERT INTO FactAccident (
    AccidentID, DateKey, TimeKey, LocationKey, WeatherKey, RoadFeatureKey,
    EnvironmentKey, SeverityKey, SourceKey, Start_Lat, Start_Lng, IsRushHour,
    AccidentCount, Distance_mi, Duration_Minutes, Temperature_F, Wind_Chill_F,
    Humidity_pct, Pressure_in, Visibility_mi, Wind_Speed_mph, Precipitation_in
)
SELECT
    s.ID,
    YEAR(s.Start_Time) * 10000 + MONTH(s.Start_Time) * 100 + DAY(s.Start_Time) AS DateKey,
    HOUR(s.Start_Time) * 100 + MINUTE(s.Start_Time) AS TimeKey,
    loc.LocationKey,
    w.WeatherKey,
    rf.RoadFeatureKey,
    env.EnvironmentKey,
    sev.SeverityKey,
    src.SourceKey,
    s.Start_Lat,
    s.Start_Lng,
    s.Is_Rush_Hour,
    1 AS AccidentCount,
    s.Distance_mi,
    s.Duration_Minutes,
    s.Temperature_F,
    s.Wind_Chill_F,
    s.Humidity_pct,
    s.Pressure_in,
    s.Visibility_mi,
    s.Wind_Speed_mph,
    s.Precipitation_in
FROM StgAccident s
JOIN DimState st
    ON st.StateCode = s.State
JOIN DimCounty co
    ON co.CountyName = s.County AND co.StateKey = st.StateKey
JOIN DimCity ci
    ON ci.CityName = s.City AND ci.CountyKey = co.CountyKey
JOIN DimLocation loc
    ON loc.CityKey = ci.CityKey
   AND loc.Street = s.Street
   AND loc.Zipcode = s.Zipcode
   AND loc.AirportCode = s.Airport_Code
JOIN DimWeather w
    ON w.WeatherCondition = s.Weather_Condition
   AND w.TempLevel = s.Temp_Level
   AND w.HumidityLevel = s.Humidity_Level
   AND w.WindLevel = s.Wind_Level
   AND w.PrecipLevel = s.Precip_Level
JOIN DimRoadFeature rf
    ON rf.Amenity = s.Amenity
   AND rf.Bump = s.Bump
   AND rf.Crossing = s.Crossing
   AND rf.Give_Way = s.Give_Way
   AND rf.Junction = s.Junction
   AND rf.No_Exit = s.No_Exit
   AND rf.Railway = s.Railway
   AND rf.Roundabout = s.Roundabout
   AND rf.Station = s.Station
   AND rf.Stop = s.Stop
   AND rf.Traffic_Calming = s.Traffic_Calming
   AND rf.Traffic_Signal = s.Traffic_Signal
   AND rf.Turning_Loop = s.Turning_Loop
JOIN DimEnvironment env
    ON env.SunriseSunset = s.Sunrise_Sunset
   AND env.CivilTwilight = s.Civil_Twilight
   AND env.NauticalTwilight = s.Nautical_Twilight
   AND env.AstronomicalTwilight = s.Astronomical_Twilight
   AND env.VisibilityLevel = s.Visibility_Level
JOIN DimSeverity sev
    ON sev.SeverityValue = s.Severity
JOIN DimSource src
    ON src.SourceCode = s.Source;

-- ----------------------------------------------------------------------------
-- BƯỚC 5: NẠP 4 BẢNG FACT CHUYÊN ĐỀ TRONG GALAXY SCHEMA (FACT CONSTELLATION)
-- ----------------------------------------------------------------------------

-- 5.1. FactWeatherImpact (Grain: Ngày x Thành phố x Nhóm thời tiết)
INSERT INTO FactWeatherImpact (
    DateKey, CityKey, WeatherGroupKey,
    TotalAccidents, SevereAccidents, AvgSeverity,
    AvgTemperature_F, AvgHumidity_pct, AvgVisibility_mi,
    AvgWindSpeed_mph, TotalPrecipitation_in, AvgDuration_Minutes
)
SELECT
    fa.DateKey,
    loc.CityKey,
    w.WeatherGroupKey,
    SUM(fa.AccidentCount) AS TotalAccidents,
    SUM(CASE WHEN sev.SeverityValue >= 3 THEN 1 ELSE 0 END) AS SevereAccidents,
    ROUND(AVG(sev.SeverityValue), 4) AS AvgSeverity,
    ROUND(AVG(fa.Temperature_F), 2) AS AvgTemperature_F,
    ROUND(AVG(fa.Humidity_pct), 2) AS AvgHumidity_pct,
    ROUND(AVG(fa.Visibility_mi), 2) AS AvgVisibility_mi,
    ROUND(AVG(fa.Wind_Speed_mph), 2) AS AvgWindSpeed_mph,
    ROUND(SUM(fa.Precipitation_in), 3) AS TotalPrecipitation_in,
    ROUND(AVG(fa.Duration_Minutes), 2) AS AvgDuration_Minutes
FROM FactAccident fa
JOIN DimLocation loc ON fa.LocationKey = loc.LocationKey
JOIN DimWeather w ON fa.WeatherKey = w.WeatherKey
JOIN DimSeverity sev ON fa.SeverityKey = sev.SeverityKey
GROUP BY fa.DateKey, loc.CityKey, w.WeatherGroupKey;

-- 5.2. FactRoadSafety (Grain: Quận/Hạt x Đặc điểm hạ tầng x Môi trường ánh sáng x Mức độ)
INSERT INTO FactRoadSafety (
    CountyKey, RoadFeatureKey, EnvironmentKey, SeverityKey,
    TotalAccidents, TotalDistance_mi, AvgDistance_mi, AvgDuration_Minutes, AvgVisibility_mi
)
SELECT
    ci.CountyKey,
    fa.RoadFeatureKey,
    fa.EnvironmentKey,
    fa.SeverityKey,
    SUM(fa.AccidentCount) AS TotalAccidents,
    ROUND(SUM(fa.Distance_mi), 3) AS TotalDistance_mi,
    ROUND(AVG(fa.Distance_mi), 3) AS AvgDistance_mi,
    ROUND(AVG(fa.Duration_Minutes), 2) AS AvgDuration_Minutes,
    ROUND(AVG(fa.Visibility_mi), 2) AS AvgVisibility_mi
FROM FactAccident fa
JOIN DimLocation loc ON fa.LocationKey = loc.LocationKey
JOIN DimCity ci ON loc.CityKey = ci.CityKey
GROUP BY ci.CountyKey, fa.RoadFeatureKey, fa.EnvironmentKey, fa.SeverityKey;

-- 5.3. FactTrafficTime (Grain: Ngày x Khung giờ tròn HH00 x Quận/Hạt)
INSERT INTO FactTrafficTime (
    DateKey, TimeKey, CountyKey,
    TotalAccidents, SevereAccidents, RushHourAccidents, NightAccidents,
    AvgSeverity, AvgDuration_Minutes, TotalDistance_mi
)
SELECT
    fa.DateKey,
    (tm.HourNumber * 100) AS TimeKey,
    ci.CountyKey,
    SUM(fa.AccidentCount) AS TotalAccidents,
    SUM(CASE WHEN sev.SeverityValue >= 3 THEN 1 ELSE 0 END) AS SevereAccidents,
    SUM(fa.IsRushHour) AS RushHourAccidents,
    SUM(CASE WHEN env.SunriseSunset = 'Night' THEN 1 ELSE 0 END) AS NightAccidents,
    ROUND(AVG(sev.SeverityValue), 4) AS AvgSeverity,
    ROUND(AVG(fa.Duration_Minutes), 2) AS AvgDuration_Minutes,
    ROUND(SUM(fa.Distance_mi), 3) AS TotalDistance_mi
FROM FactAccident fa
JOIN DimTime tm ON fa.TimeKey = tm.TimeKey
JOIN DimLocation loc ON fa.LocationKey = loc.LocationKey
JOIN DimCity ci ON loc.CityKey = ci.CityKey
JOIN DimSeverity sev ON fa.SeverityKey = sev.SeverityKey
JOIN DimEnvironment env ON fa.EnvironmentKey = env.EnvironmentKey
GROUP BY fa.DateKey, (tm.HourNumber * 100), ci.CountyKey;

-- 5.4. FactSeveritySummary (Grain: Ngày x Bang x Nhóm thời tiết x Hạ tầng x Mức độ)
INSERT INTO FactSeveritySummary (
    DateKey, StateKey, WeatherGroupKey, RoadFeatureKey, SeverityKey,
    AccidentCount, TotalDistance_mi, AvgDistance_mi, AvgDuration_Minutes,
    AvgTemperature_F, AvgVisibility_mi
)
SELECT
    fa.DateKey,
    co.StateKey,
    w.WeatherGroupKey,
    fa.RoadFeatureKey,
    fa.SeverityKey,
    SUM(fa.AccidentCount) AS AccidentCount,
    ROUND(SUM(fa.Distance_mi), 3) AS TotalDistance_mi,
    ROUND(AVG(fa.Distance_mi), 3) AS AvgDistance_mi,
    ROUND(AVG(fa.Duration_Minutes), 2) AS AvgDuration_Minutes,
    ROUND(AVG(fa.Temperature_F), 2) AS AvgTemperature_F,
    ROUND(AVG(fa.Visibility_mi), 2) AS AvgVisibility_mi
FROM FactAccident fa
JOIN DimLocation loc ON fa.LocationKey = loc.LocationKey
JOIN DimCity ci ON loc.CityKey = ci.CityKey
JOIN DimCounty co ON ci.CountyKey = co.CountyKey
JOIN DimWeather w ON fa.WeatherKey = w.WeatherKey
GROUP BY fa.DateKey, co.StateKey, w.WeatherGroupKey, fa.RoadFeatureKey, fa.SeverityKey;
