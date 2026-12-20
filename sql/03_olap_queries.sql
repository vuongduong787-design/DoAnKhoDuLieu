-- ============================================================================
-- BỘ TRUY VẤN PHÂN TÍCH ĐA CHIỀU OLAP (GALAXY & SNOWFLAKE SCHEMA)
-- Database: DW_TrafficAccident (MariaDB / MySQL)
-- Bao gồm: ROLLUP, Drill-Down Snowflake, Slice & Dice, Window Functions,
--          Drill-Across giữa nhiều bảng Fact (Fact Constellation) & Đối soát ETL
-- ============================================================================

USE DW_TrafficAccident;

-- ----------------------------------------------------------------------------
-- TRUY VẤN 1 [OLAP ROLLUP]: Tổng hợp số vụ & mức độ nghiêm trọng theo Năm -> Quý -> Tháng
-- ----------------------------------------------------------------------------
SELECT
    COALESCE(CAST(d.YearNumber AS CHAR), 'ALL_YEARS') AS Nam,
    COALESCE(d.QuarterName, 'ALL_QUARTERS') AS Quy,
    COALESCE(CAST(d.MonthNumber AS CHAR), 'ALL_MONTHS') AS Thang,
    SUM(fa.AccidentCount) AS TongSoVu,
    SUM(CASE WHEN sv.SeverityValue >= 3 THEN 1 ELSE 0 END) AS SoVuNghiemTrong,
    ROUND(SUM(CASE WHEN sv.SeverityValue >= 3 THEN 1 ELSE 0 END) * 100.0 / SUM(fa.AccidentCount), 2) AS TyLeNghiemTrong_Pct,
    ROUND(AVG(fa.Duration_Minutes), 2) AS ThoiLuongTB_Phut
FROM FactAccident fa
JOIN DimDate d ON fa.DateKey = d.DateKey
JOIN DimSeverity sv ON fa.SeverityKey = sv.SeverityKey
GROUP BY d.YearNumber, d.QuarterName, d.MonthNumber WITH ROLLUP;

-- ----------------------------------------------------------------------------
-- TRUY VẤN 2 [SNOWFLAKE DRILL-DOWN]: Phân cấp Địa lý Bang -> Quận/Hạt -> Thành phố (Top 15)
-- ----------------------------------------------------------------------------
SELECT
    st.StateCode,
    st.StateName AS Bang,
    co.CountyName AS QuanHat,
    ci.CityName AS ThanhPho,
    SUM(fa.AccidentCount) AS TongSoVu,
    ROUND(AVG(sv.SeverityValue), 3) AS MucDoNghiemTrongTB,
    ROUND(AVG(fa.Distance_mi), 3) AS QuangDuongAnhHuongTB_Dam,
    ROUND(AVG(fa.Duration_Minutes), 2) AS ThoiLuongTB_Phut
FROM FactAccident fa
JOIN DimLocation loc ON fa.LocationKey = loc.LocationKey
JOIN DimCity ci ON loc.CityKey = ci.CityKey
JOIN DimCounty co ON ci.CountyKey = co.CountyKey
JOIN DimState st ON co.StateKey = st.StateKey
JOIN DimSeverity sv ON fa.SeverityKey = sv.SeverityKey
GROUP BY st.StateCode, st.StateName, co.CountyName, ci.CityName
ORDER BY TongSoVu DESC
LIMIT 15;

-- ----------------------------------------------------------------------------
-- TRUY VẤN 3 [GALAXY FACT - HEATMAP SLICE & DICE]: Ma trận Thứ trong tuần x Khung giờ (FactTrafficTime)
-- ----------------------------------------------------------------------------
SELECT
    d.DayOfWeekNumber,
    d.DayOfWeekName AS ThuTrongTuan,
    tm.HourNumber AS Gio,
    SUM(ftt.TotalAccidents) AS TongSoVu,
    SUM(ftt.SevereAccidents) AS SoVuNghiemTrong,
    SUM(ftt.RushHourAccidents) AS SoVuGioCaoDiem
FROM FactTrafficTime ftt
JOIN DimDate d ON ftt.DateKey = d.DateKey
JOIN DimTime tm ON ftt.TimeKey = tm.TimeKey
GROUP BY d.DayOfWeekNumber, d.DayOfWeekName, tm.HourNumber
ORDER BY d.DayOfWeekNumber, tm.HourNumber;

-- ----------------------------------------------------------------------------
-- TRUY VẤN 4 [SNOWFLAKE WEATHER]: Phân tích tác động Nhóm thời tiết (FactWeatherImpact + DimWeatherGroup)
-- ----------------------------------------------------------------------------
SELECT
    wg.WeatherGroupName AS NhomThoiTiet,
    wg.RiskLevel AS MucRuiRo,
    SUM(fwi.TotalAccidents) AS TongSoVu,
    SUM(fwi.SevereAccidents) AS SoVuNghiemTrong,
    ROUND(SUM(fwi.SevereAccidents) * 100.0 / SUM(fwi.TotalAccidents), 2) AS TyLeNghiemTrong_Pct,
    ROUND(SUM(fwi.AvgVisibility_mi * fwi.TotalAccidents) / SUM(fwi.TotalAccidents), 2) AS TamNhinTB_Dam,
    ROUND(SUM(fwi.AvgTemperature_F * fwi.TotalAccidents) / SUM(fwi.TotalAccidents), 1) AS NhietDoTB_F,
    ROUND(SUM(fwi.AvgDuration_Minutes * fwi.TotalAccidents) / SUM(fwi.TotalAccidents), 2) AS ThoiLuongTB_Phut
FROM FactWeatherImpact fwi
JOIN DimWeatherGroup wg ON fwi.WeatherGroupKey = wg.WeatherGroupKey
GROUP BY wg.WeatherGroupKey, wg.WeatherGroupName, wg.RiskLevel
ORDER BY TongSoVu DESC;

-- ----------------------------------------------------------------------------
-- TRUY VẤN 5 [GALAXY FACT - ROAD & LIGHTING]: Hạ tầng đường bộ x Ngày/Đêm (FactRoadSafety)
-- ----------------------------------------------------------------------------
SELECT
    rf.PrimaryFeature AS DacDiemHaTang,
    env.SunriseSunset AS AnhSang,
    SUM(frs.TotalAccidents) AS TongSoVu,
    SUM(CASE WHEN sv.SeverityValue >= 3 THEN frs.TotalAccidents ELSE 0 END) AS SoVuNghiemTrong,
    ROUND(
        SUM(CASE WHEN sv.SeverityValue >= 3 THEN frs.TotalAccidents ELSE 0 END) * 100.0
        / SUM(frs.TotalAccidents), 2
    ) AS TyLeNghiemTrong_Pct,
    ROUND(SUM(frs.TotalDistance_mi) / SUM(frs.TotalAccidents), 3) AS QuangDuongTB_Dam
FROM FactRoadSafety frs
JOIN DimRoadFeature rf ON frs.RoadFeatureKey = rf.RoadFeatureKey
JOIN DimEnvironment env ON frs.EnvironmentKey = env.EnvironmentKey
JOIN DimSeverity sv ON frs.SeverityKey = sv.SeverityKey
GROUP BY rf.PrimaryFeature, env.SunriseSunset
ORDER BY TongSoVu DESC;

-- ----------------------------------------------------------------------------
-- TRUY VẤN 6 [ROAD CATEGORY]: Phân bố mức độ nghiêm trọng theo Cấp độ Tuyến đường
-- ----------------------------------------------------------------------------
SELECT
    loc.RoadCategory AS CapTuyenDuong,
    SUM(fa.AccidentCount) AS TongSoVu,
    SUM(CASE WHEN sv.SeverityValue = 1 THEN 1 ELSE 0 END) AS MucDo_1,
    SUM(CASE WHEN sv.SeverityValue = 2 THEN 1 ELSE 0 END) AS MucDo_2,
    SUM(CASE WHEN sv.SeverityValue = 3 THEN 1 ELSE 0 END) AS MucDo_3,
    SUM(CASE WHEN sv.SeverityValue = 4 THEN 1 ELSE 0 END) AS MucDo_4,
    ROUND(SUM(CASE WHEN sv.SeverityValue >= 3 THEN 1 ELSE 0 END) * 100.0 / SUM(fa.AccidentCount), 2) AS TyLeNghiemTrong_Pct
FROM FactAccident fa
JOIN DimLocation loc ON fa.LocationKey = loc.LocationKey
JOIN DimSeverity sv ON fa.SeverityKey = sv.SeverityKey
GROUP BY loc.RoadCategory
ORDER BY TongSoVu DESC;

-- ----------------------------------------------------------------------------
-- TRUY VẤN 7 [WINDOW FUNCTION]: Xếp hạng Top 5 Thành phố tai nạn cao nhất trong mỗi Bang
-- ----------------------------------------------------------------------------
WITH CityStats AS (
    SELECT
        st.StateName,
        ci.CityName,
        SUM(fa.AccidentCount) AS TotalAccidents,
        ROUND(AVG(sv.SeverityValue), 2) AS AvgSeverity,
        DENSE_RANK() OVER (PARTITION BY st.StateName ORDER BY SUM(fa.AccidentCount) DESC) AS RankInState
    FROM FactAccident fa
    JOIN DimLocation loc ON fa.LocationKey = loc.LocationKey
    JOIN DimCity ci ON loc.CityKey = ci.CityKey
    JOIN DimCounty co ON ci.CountyKey = co.CountyKey
    JOIN DimState st ON co.StateKey = st.StateKey
    JOIN DimSeverity sv ON fa.SeverityKey = sv.SeverityKey
    GROUP BY st.StateName, ci.CityName
)
SELECT StateName, RankInState, CityName, TotalAccidents, AvgSeverity
FROM CityStats
WHERE RankInState <= 5
ORDER BY StateName, RankInState;

-- ----------------------------------------------------------------------------
-- TRUY VẤN 8 [DRILL-ACROSS GALAXY SCHEMA]: Kết hợp 2 bảng Fact (FactTrafficTime + FactWeatherImpact)
-- thông qua chiều dùng chung DimDate để đối chiếu mật độ giờ cao điểm vào ngày thời tiết xấu
-- ----------------------------------------------------------------------------
WITH DailyTraffic AS (
    SELECT
        DateKey,
        SUM(TotalAccidents) AS DailyAccidents,
        SUM(RushHourAccidents) AS DailyRushHourAccidents,
        SUM(NightAccidents) AS DailyNightAccidents
    FROM FactTrafficTime
    GROUP BY DateKey
),
DailyBadWeather AS (
    SELECT
        fwi.DateKey,
        SUM(CASE WHEN wg.WeatherGroupName IN ('Rain / Drizzle', 'Fog / Haze / Mist', 'Snow / Ice', 'Storm / Windy')
                 THEN fwi.TotalAccidents ELSE 0 END) AS BadWeatherAccidents
    FROM FactWeatherImpact fwi
    JOIN DimWeatherGroup wg ON fwi.WeatherGroupKey = wg.WeatherGroupKey
    GROUP BY fwi.DateKey
)
SELECT
    d.YearNumber AS Nam,
    d.MonthNumber AS Thang,
    COUNT(DISTINCT d.DateKey) AS SoNgayGhiNhan,
    SUM(dt.DailyAccidents) AS TongSoVu,
    SUM(dt.DailyRushHourAccidents) AS SoVuGioCaoDiem,
    SUM(dbw.BadWeatherAccidents) AS SoVuThoiTietXau,
    ROUND(SUM(dbw.BadWeatherAccidents) * 100.0 / SUM(dt.DailyAccidents), 2) AS TyLeThoiTietXau_Pct
FROM DimDate d
JOIN DailyTraffic dt ON d.DateKey = dt.DateKey
JOIN DailyBadWeather dbw ON d.DateKey = dbw.DateKey
GROUP BY d.YearNumber, d.MonthNumber
ORDER BY d.YearNumber, d.MonthNumber;

-- ----------------------------------------------------------------------------
-- TRUY VẤN 9 [ETL RECONCILIATION]: Đối soát toàn vẹn số liệu giữa Staging và 5 bảng Fact
-- ----------------------------------------------------------------------------
SELECT 'StgAccident (COUNT)' AS NguonDoiSoat, COUNT(*) AS TongSoVu FROM StgAccident
UNION ALL
SELECT 'FactAccident (SUM AccidentCount)', SUM(AccidentCount) FROM FactAccident
UNION ALL
SELECT 'FactWeatherImpact (SUM TotalAccidents)', SUM(TotalAccidents) FROM FactWeatherImpact
UNION ALL
SELECT 'FactRoadSafety (SUM TotalAccidents)', SUM(TotalAccidents) FROM FactRoadSafety
UNION ALL
SELECT 'FactTrafficTime (SUM TotalAccidents)', SUM(TotalAccidents) FROM FactTrafficTime
UNION ALL
SELECT 'FactSeveritySummary (SUM AccidentCount)', SUM(AccidentCount) FROM FactSeveritySummary;
