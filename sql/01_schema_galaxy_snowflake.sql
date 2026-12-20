-- ============================================================================
-- KHO DỮ LIỆU PHÂN TÍCH TAI NẠN GIAO THÔNG (DW_TrafficAccident)
-- Kiến trúc: Fact Constellation (Galaxy Schema) kết hợp Snowflake Dimensions
-- Hệ quản trị CSDL: MySQL / MariaDB (XAMPP)
-- Tổng số bảng: 17 bảng (1 Staging + 12 Dimensions + 5 Fact Tables)
-- ============================================================================

CREATE DATABASE IF NOT EXISTS DW_TrafficAccident
    CHARACTER SET utf8mb4
    COLLATE utf8mb4_unicode_ci;

USE DW_TrafficAccident;

SET FOREIGN_KEY_CHECKS = 0;

DROP TABLE IF EXISTS FactSeveritySummary;
DROP TABLE IF EXISTS FactTrafficTime;
DROP TABLE IF EXISTS FactRoadSafety;
DROP TABLE IF EXISTS FactWeatherImpact;
DROP TABLE IF EXISTS FactAccident;

DROP TABLE IF EXISTS DimLocation;
DROP TABLE IF EXISTS DimCity;
DROP TABLE IF EXISTS DimCounty;
DROP TABLE IF EXISTS DimState;

DROP TABLE IF EXISTS DimWeather;
DROP TABLE IF EXISTS DimWeatherGroup;

DROP TABLE IF EXISTS DimRoadFeature;
DROP TABLE IF EXISTS DimEnvironment;
DROP TABLE IF EXISTS DimSeverity;
DROP TABLE IF EXISTS DimSource;
DROP TABLE IF EXISTS DimTime;
DROP TABLE IF EXISTS DimDate;
DROP TABLE IF EXISTS StgAccident;

SET FOREIGN_KEY_CHECKS = 1;

-- ============================================================================
-- 1. VÙNG TRUNG GIAN (STAGING AREA)
-- ============================================================================
CREATE TABLE StgAccident (
    ID VARCHAR(30) PRIMARY KEY,
    Source VARCHAR(50),
    Severity TINYINT,
    Start_Time DATETIME,
    End_Time DATETIME,
    Start_Lat DOUBLE,
    Start_Lng DOUBLE,
    Distance_mi DOUBLE,
    Description TEXT,
    Street VARCHAR(190),
    City VARCHAR(100),
    County VARCHAR(100),
    State VARCHAR(20),
    Zipcode VARCHAR(30),
    Country VARCHAR(50),
    Timezone VARCHAR(50),
    Airport_Code VARCHAR(20),
    Weather_Timestamp DATETIME NULL,
    Temperature_F DOUBLE,
    Wind_Chill_F DOUBLE,
    Humidity_pct DOUBLE,
    Pressure_in DOUBLE,
    Visibility_mi DOUBLE,
    Wind_Direction VARCHAR(30),
    Wind_Speed_mph DOUBLE,
    Precipitation_in DOUBLE,
    Weather_Condition VARCHAR(100),
    Amenity TINYINT(1),
    Bump TINYINT(1),
    Crossing TINYINT(1),
    Give_Way TINYINT(1),
    Junction TINYINT(1),
    No_Exit TINYINT(1),
    Railway TINYINT(1),
    Roundabout TINYINT(1),
    Station TINYINT(1),
    Stop TINYINT(1),
    Traffic_Calming TINYINT(1),
    Traffic_Signal TINYINT(1),
    Turning_Loop TINYINT(1),
    Sunrise_Sunset VARCHAR(20),
    Civil_Twilight VARCHAR(20),
    Nautical_Twilight VARCHAR(20),
    Astronomical_Twilight VARCHAR(20),
    Duration_Minutes DOUBLE,
    Road_Category VARCHAR(50),
    Weather_Group VARCHAR(60),
    Temp_Level VARCHAR(30),
    Humidity_Level VARCHAR(30),
    Visibility_Level VARCHAR(40),
    Wind_Level VARCHAR(30),
    Precip_Level VARCHAR(40),
    Is_Weekend TINYINT(1),
    Is_Rush_Hour TINYINT(1),
    Period_Of_Day VARCHAR(40),
    INDEX idx_stg_start_time (Start_Time),
    INDEX idx_stg_geo (State, County, City),
    INDEX idx_stg_weather (Weather_Group, Weather_Condition)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ============================================================================
-- 2. NHÁNH SNOWFLAKE 1: PHÂN CẤP ĐỊA LÝ (DimLocation -> DimCity -> DimCounty -> DimState)
-- ============================================================================
CREATE TABLE DimState (
    StateKey INT AUTO_INCREMENT PRIMARY KEY,
    StateCode VARCHAR(10) NOT NULL UNIQUE,
    StateName VARCHAR(100) NOT NULL,
    Country VARCHAR(50) NOT NULL,
    TimezoneRegion VARCHAR(50) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE DimCounty (
    CountyKey INT AUTO_INCREMENT PRIMARY KEY,
    CountyName VARCHAR(100) NOT NULL,
    StateKey INT NOT NULL,
    UNIQUE KEY uk_county_state (CountyName, StateKey),
    CONSTRAINT fk_county_state FOREIGN KEY (StateKey) REFERENCES DimState(StateKey)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE DimCity (
    CityKey INT AUTO_INCREMENT PRIMARY KEY,
    CityName VARCHAR(100) NOT NULL,
    CountyKey INT NOT NULL,
    UNIQUE KEY uk_city_county (CityName, CountyKey),
    CONSTRAINT fk_city_county FOREIGN KEY (CountyKey) REFERENCES DimCounty(CountyKey)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE DimLocation (
    LocationKey INT AUTO_INCREMENT PRIMARY KEY,
    Street VARCHAR(190) NOT NULL,
    RoadCategory VARCHAR(50) NOT NULL,
    Zipcode VARCHAR(30) NOT NULL,
    AirportCode VARCHAR(20) NOT NULL,
    CityKey INT NOT NULL,
    UNIQUE KEY uk_location (CityKey, Street, Zipcode, AirportCode),
    CONSTRAINT fk_location_city FOREIGN KEY (CityKey) REFERENCES DimCity(CityKey)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ============================================================================
-- 3. NHÁNH SNOWFLAKE 2: PHÂN CẤP THỜI TIẾT (DimWeather -> DimWeatherGroup)
-- ============================================================================
CREATE TABLE DimWeatherGroup (
    WeatherGroupKey INT AUTO_INCREMENT PRIMARY KEY,
    WeatherGroupName VARCHAR(60) NOT NULL UNIQUE,
    RiskLevel VARCHAR(30) NOT NULL,
    GroupDescription VARCHAR(255) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE DimWeather (
    WeatherKey INT AUTO_INCREMENT PRIMARY KEY,
    WeatherCondition VARCHAR(100) NOT NULL,
    TempLevel VARCHAR(30) NOT NULL,
    HumidityLevel VARCHAR(30) NOT NULL,
    WindLevel VARCHAR(30) NOT NULL,
    PrecipLevel VARCHAR(40) NOT NULL,
    WeatherGroupKey INT NOT NULL,
    UNIQUE KEY uk_weather_detail (WeatherCondition, TempLevel, HumidityLevel, WindLevel, PrecipLevel),
    CONSTRAINT fk_weather_group FOREIGN KEY (WeatherGroupKey) REFERENCES DimWeatherGroup(WeatherGroupKey)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ============================================================================
-- 4. CÁC BẢNG CHIỀU DÙNG CHUNG (CONFORMED SHARED DIMENSIONS)
-- ============================================================================
CREATE TABLE DimDate (
    DateKey INT PRIMARY KEY,
    FullDate DATE NOT NULL UNIQUE,
    DayNumber TINYINT NOT NULL,
    MonthNumber TINYINT NOT NULL,
    MonthName VARCHAR(20) NOT NULL,
    QuarterNumber TINYINT NOT NULL,
    QuarterName VARCHAR(10) NOT NULL,
    YearNumber SMALLINT NOT NULL,
    DayOfWeekNumber TINYINT NOT NULL,
    DayOfWeekName VARCHAR(20) NOT NULL,
    IsWeekend TINYINT(1) NOT NULL,
    INDEX idx_date_ym (YearNumber, MonthNumber)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE DimTime (
    TimeKey INT PRIMARY KEY,
    HourNumber TINYINT NOT NULL,
    MinuteNumber TINYINT NOT NULL,
    PeriodOfDay VARCHAR(40) NOT NULL,
    IsRushHourWindow TINYINT(1) NOT NULL,
    INDEX idx_time_hour (HourNumber)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE DimRoadFeature (
    RoadFeatureKey INT AUTO_INCREMENT PRIMARY KEY,
    Amenity TINYINT(1) NOT NULL,
    Bump TINYINT(1) NOT NULL,
    Crossing TINYINT(1) NOT NULL,
    Give_Way TINYINT(1) NOT NULL,
    Junction TINYINT(1) NOT NULL,
    No_Exit TINYINT(1) NOT NULL,
    Railway TINYINT(1) NOT NULL,
    Roundabout TINYINT(1) NOT NULL,
    Station TINYINT(1) NOT NULL,
    Stop TINYINT(1) NOT NULL,
    Traffic_Calming TINYINT(1) NOT NULL,
    Traffic_Signal TINYINT(1) NOT NULL,
    Turning_Loop TINYINT(1) NOT NULL,
    FeatureCount TINYINT NOT NULL,
    PrimaryFeature VARCHAR(50) NOT NULL,
    UNIQUE KEY uk_road_features (
        Amenity, Bump, Crossing, Give_Way, Junction, No_Exit,
        Railway, Roundabout, Station, Stop, Traffic_Calming, Traffic_Signal, Turning_Loop
    )
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE DimEnvironment (
    EnvironmentKey INT AUTO_INCREMENT PRIMARY KEY,
    SunriseSunset VARCHAR(20) NOT NULL,
    CivilTwilight VARCHAR(20) NOT NULL,
    NauticalTwilight VARCHAR(20) NOT NULL,
    AstronomicalTwilight VARCHAR(20) NOT NULL,
    VisibilityLevel VARCHAR(40) NOT NULL,
    UNIQUE KEY uk_environment (SunriseSunset, CivilTwilight, NauticalTwilight, AstronomicalTwilight, VisibilityLevel)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE DimSeverity (
    SeverityKey INT AUTO_INCREMENT PRIMARY KEY,
    SeverityValue TINYINT NOT NULL UNIQUE,
    SeverityLabel VARCHAR(40) NOT NULL,
    ImpactLevel VARCHAR(40) NOT NULL,
    SeverityDescription VARCHAR(255) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE DimSource (
    SourceKey INT AUTO_INCREMENT PRIMARY KEY,
    SourceCode VARCHAR(50) NOT NULL UNIQUE,
    SourceDescription VARCHAR(150) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ============================================================================
-- 5. FACT CONSTELLATION (GALAXY SCHEMA) — 5 BẢNG SỰ KIỆN PHÂN TÍCH ĐA GÓC ĐỘ
-- ============================================================================

-- 5.1. FactAccident: Bảng Fact giao dịch chi tiết (Grain: 1 dòng = 1 vụ tai nạn)
CREATE TABLE FactAccident (
    AccidentFactKey BIGINT AUTO_INCREMENT PRIMARY KEY,
    AccidentID VARCHAR(30) NOT NULL UNIQUE,
    DateKey INT NOT NULL,
    TimeKey INT NOT NULL,
    LocationKey INT NOT NULL,
    WeatherKey INT NOT NULL,
    RoadFeatureKey INT NOT NULL,
    EnvironmentKey INT NOT NULL,
    SeverityKey INT NOT NULL,
    SourceKey INT NOT NULL,
    Start_Lat DOUBLE NOT NULL,
    Start_Lng DOUBLE NOT NULL,
    IsRushHour TINYINT(1) NOT NULL,
    AccidentCount INT NOT NULL DEFAULT 1,
    Distance_mi DOUBLE NOT NULL,
    Duration_Minutes DOUBLE NOT NULL,
    Temperature_F DOUBLE NOT NULL,
    Wind_Chill_F DOUBLE NOT NULL,
    Humidity_pct DOUBLE NOT NULL,
    Pressure_in DOUBLE NOT NULL,
    Visibility_mi DOUBLE NOT NULL,
    Wind_Speed_mph DOUBLE NOT NULL,
    Precipitation_in DOUBLE NOT NULL,
    INDEX idx_fa_date (DateKey),
    INDEX idx_fa_time (TimeKey),
    INDEX idx_fa_loc (LocationKey),
    INDEX idx_fa_weather (WeatherKey),
    INDEX idx_fa_road (RoadFeatureKey),
    INDEX idx_fa_sev (SeverityKey),
    CONSTRAINT fk_fa_date FOREIGN KEY (DateKey) REFERENCES DimDate(DateKey),
    CONSTRAINT fk_fa_time FOREIGN KEY (TimeKey) REFERENCES DimTime(TimeKey),
    CONSTRAINT fk_fa_location FOREIGN KEY (LocationKey) REFERENCES DimLocation(LocationKey),
    CONSTRAINT fk_fa_weather FOREIGN KEY (WeatherKey) REFERENCES DimWeather(WeatherKey),
    CONSTRAINT fk_fa_road FOREIGN KEY (RoadFeatureKey) REFERENCES DimRoadFeature(RoadFeatureKey),
    CONSTRAINT fk_fa_env FOREIGN KEY (EnvironmentKey) REFERENCES DimEnvironment(EnvironmentKey),
    CONSTRAINT fk_fa_severity FOREIGN KEY (SeverityKey) REFERENCES DimSeverity(SeverityKey),
    CONSTRAINT fk_fa_source FOREIGN KEY (SourceKey) REFERENCES DimSource(SourceKey)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 5.2. FactWeatherImpact: Bảng Fact tổng hợp tác động thời tiết (Grain: Ngày x Thành phố x Nhóm thời tiết)
CREATE TABLE FactWeatherImpact (
    WeatherFactKey BIGINT AUTO_INCREMENT PRIMARY KEY,
    DateKey INT NOT NULL,
    CityKey INT NOT NULL,
    WeatherGroupKey INT NOT NULL,
    TotalAccidents INT NOT NULL,
    SevereAccidents INT NOT NULL,
    AvgSeverity DOUBLE NOT NULL,
    AvgTemperature_F DOUBLE NOT NULL,
    AvgHumidity_pct DOUBLE NOT NULL,
    AvgVisibility_mi DOUBLE NOT NULL,
    AvgWindSpeed_mph DOUBLE NOT NULL,
    TotalPrecipitation_in DOUBLE NOT NULL,
    AvgDuration_Minutes DOUBLE NOT NULL,
    INDEX idx_fwi_date (DateKey),
    INDEX idx_fwi_wg (WeatherGroupKey),
    CONSTRAINT fk_fwi_date FOREIGN KEY (DateKey) REFERENCES DimDate(DateKey),
    CONSTRAINT fk_fwi_city FOREIGN KEY (CityKey) REFERENCES DimCity(CityKey),
    CONSTRAINT fk_fwi_wgroup FOREIGN KEY (WeatherGroupKey) REFERENCES DimWeatherGroup(WeatherGroupKey)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 5.3. FactRoadSafety: Bảng Fact phân tích hạ tầng giao thông & ánh sáng (Grain: Quận/Hạt x Đặc điểm đường x Môi trường x Mức độ)
CREATE TABLE FactRoadSafety (
    RoadFactKey BIGINT AUTO_INCREMENT PRIMARY KEY,
    CountyKey INT NOT NULL,
    RoadFeatureKey INT NOT NULL,
    EnvironmentKey INT NOT NULL,
    SeverityKey INT NOT NULL,
    TotalAccidents INT NOT NULL,
    TotalDistance_mi DOUBLE NOT NULL,
    AvgDistance_mi DOUBLE NOT NULL,
    AvgDuration_Minutes DOUBLE NOT NULL,
    AvgVisibility_mi DOUBLE NOT NULL,
    INDEX idx_frs_county (CountyKey),
    INDEX idx_frs_road (RoadFeatureKey),
    CONSTRAINT fk_frs_county FOREIGN KEY (CountyKey) REFERENCES DimCounty(CountyKey),
    CONSTRAINT fk_frs_road FOREIGN KEY (RoadFeatureKey) REFERENCES DimRoadFeature(RoadFeatureKey),
    CONSTRAINT fk_frs_env FOREIGN KEY (EnvironmentKey) REFERENCES DimEnvironment(EnvironmentKey),
    CONSTRAINT fk_frs_severity FOREIGN KEY (SeverityKey) REFERENCES DimSeverity(SeverityKey)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 5.4. FactTrafficTime: Bảng Fact phân tích mật độ theo khung giờ & giờ cao điểm (Grain: Ngày x Giờ tròn HH00 x Quận/Hạt)
CREATE TABLE FactTrafficTime (
    TrafficTimeFactKey BIGINT AUTO_INCREMENT PRIMARY KEY,
    DateKey INT NOT NULL,
    TimeKey INT NOT NULL,
    CountyKey INT NOT NULL,
    TotalAccidents INT NOT NULL,
    SevereAccidents INT NOT NULL,
    RushHourAccidents INT NOT NULL,
    NightAccidents INT NOT NULL,
    AvgSeverity DOUBLE NOT NULL,
    AvgDuration_Minutes DOUBLE NOT NULL,
    TotalDistance_mi DOUBLE NOT NULL,
    INDEX idx_ftt_date_time (DateKey, TimeKey),
    CONSTRAINT fk_ftt_date FOREIGN KEY (DateKey) REFERENCES DimDate(DateKey),
    CONSTRAINT fk_ftt_time FOREIGN KEY (TimeKey) REFERENCES DimTime(TimeKey),
    CONSTRAINT fk_ftt_county FOREIGN KEY (CountyKey) REFERENCES DimCounty(CountyKey)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 5.5. FactSeveritySummary: Bảng Fact đối sánh mức độ nghiêm trọng đa chiều (Grain: Ngày x Bang x Nhóm thời tiết x Hạ tầng x Mức độ)
CREATE TABLE FactSeveritySummary (
    SeverityFactKey BIGINT AUTO_INCREMENT PRIMARY KEY,
    DateKey INT NOT NULL,
    StateKey INT NOT NULL,
    WeatherGroupKey INT NOT NULL,
    RoadFeatureKey INT NOT NULL,
    SeverityKey INT NOT NULL,
    AccidentCount INT NOT NULL,
    TotalDistance_mi DOUBLE NOT NULL,
    AvgDistance_mi DOUBLE NOT NULL,
    AvgDuration_Minutes DOUBLE NOT NULL,
    AvgTemperature_F DOUBLE NOT NULL,
    AvgVisibility_mi DOUBLE NOT NULL,
    INDEX idx_fss_sev (SeverityKey),
    CONSTRAINT fk_fss_date FOREIGN KEY (DateKey) REFERENCES DimDate(DateKey),
    CONSTRAINT fk_fss_state FOREIGN KEY (StateKey) REFERENCES DimState(StateKey),
    CONSTRAINT fk_fss_wgroup FOREIGN KEY (WeatherGroupKey) REFERENCES DimWeatherGroup(WeatherGroupKey),
    CONSTRAINT fk_fss_road FOREIGN KEY (RoadFeatureKey) REFERENCES DimRoadFeature(RoadFeatureKey),
    CONSTRAINT fk_fss_severity FOREIGN KEY (SeverityKey) REFERENCES DimSeverity(SeverityKey)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
