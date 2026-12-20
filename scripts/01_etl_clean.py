import json
import re
from pathlib import Path
import numpy as np
import pandas as pd

BASE_DIR = Path(__file__).resolve().parent.parent
RAW_FILE = BASE_DIR / "data" / "raw" / "AccidentCleanedExel.xlsx"
PROC_DIR = BASE_DIR / "data" / "processed"
PROC_DIR.mkdir(parents=True, exist_ok=True)

CLEAN_CSV = PROC_DIR / "Accident_Cleaned.csv"
MISSING_CSV = PROC_DIR / "Accident_Missing_Report.csv"
SUMMARY_JSON = PROC_DIR / "etl_quality_summary.json"

BOOL_ROAD_COLS = [
    "Amenity", "Bump", "Crossing", "Give_Way", "Junction",
    "No_Exit", "Railway", "Roundabout", "Station", "Stop",
    "Traffic_Calming", "Traffic_Signal", "Turning_Loop",
]


def classify_road_category(street: str) -> str:
    if not isinstance(street, str) or not street.strip():
        return "Local Street / Road"
    s = street.strip()
    if re.search(r"\bI-\d+\b|Freeway|\bFwy\b|Interstate", s, re.IGNORECASE):
        return "Interstate / Freeway"
    if re.search(r"\b(US|CA|OH|WV|SR)-\d+\b|State Route|Highway|\bHwy\b", s, re.IGNORECASE):
        return "Highway / State Route"
    if re.search(r"\b(Expy|Expressway|Pkwy|Parkway|Blvd|Boulevard|Tpke|Turnpike)\b", s, re.IGNORECASE):
        return "Expressway / Boulevard"
    return "Local Street / Road"


def classify_weather_group(cond: str) -> str:
    if not isinstance(cond, str) or not cond.strip() or cond.strip().lower() == "unknown":
        return "Unknown"
    c = cond.strip().lower()
    if any(k in c for k in ["thunder", "t-storm", "storm", "squall", "funnel", "tornado"]):
        return "Storm / Windy"
    if any(k in c for k in ["snow", "sleet", "ice", "freezing", "wintry", "hail"]):
        return "Snow / Ice"
    if any(k in c for k in ["rain", "drizzle", "shower", "precipitation"]):
        return "Rain / Drizzle"
    if any(k in c for k in ["fog", "mist", "haze", "smoke", "dust", "sand"]):
        return "Fog / Haze / Mist"
    if any(k in c for k in ["wind", "breezy", "blowing"]):
        return "Storm / Windy"
    if any(k in c for k in ["cloud", "overcast"]):
        return "Cloudy / Overcast"
    if any(k in c for k in ["clear", "fair"]):
        return "Clear / Fair"
    return "Cloudy / Overcast"


def main():
    print(f"[ETL] Reading raw Excel dataset: {RAW_FILE}")
    df = pd.read_excel(RAW_FILE, dtype={"ID": "string", "Zipcode": "string"})
    initial_rows, initial_cols = df.shape
    print(f"[ETL] Initial shape: {initial_rows} rows x {initial_cols} cols")

    # 1. Standardize column names & strip text whitespace
    df.columns = df.columns.str.strip()
    text_cols = df.select_dtypes(include=["object", "string"]).columns
    for col in text_cols:
        df[col] = df[col].astype("string").str.strip()
        df[col] = df[col].replace({"": pd.NA, "nan": pd.NA, "None": pd.NA})

    # Record missing report BEFORE imputation
    missing_before = df.isna().sum()
    missing_report = pd.DataFrame({
        "Column_Name": df.columns,
        "Data_Type": [str(df[c].dtype) for c in df.columns],
        "Missing_Before": [int(missing_before[c]) for c in df.columns],
        "Missing_Percent_Before": [round(float(missing_before[c]) / len(df) * 100, 2) for c in df.columns],
    })

    # 2. Deduplicate exact rows and duplicate IDs
    exact_dups = int(df.duplicated().sum())
    if exact_dups > 0:
        df = df.drop_duplicates()
    id_dups = int(df["ID"].duplicated().sum())
    if id_dups > 0:
        df = df.drop_duplicates(subset=["ID"], keep="first")

    # 3. Parse datetime columns
    for col in ["Start_Time", "End_Time", "Weather_Timestamp"]:
        df[col] = pd.to_datetime(df[col], errors="coerce")

    # Drop records without valid Start_Time (if any)
    invalid_start = int(df["Start_Time"].isna().sum())
    if invalid_start > 0:
        df = df.dropna(subset=["Start_Time"]).copy()

    # 4. Numeric standardization
    numeric_map = {
        "Severity": "Severity",
        "Start_Lat": "Start_Lat",
        "Start_Lng": "Start_Lng",
        "Distance(mi)": "Distance_mi",
        "Temperature(F)": "Temperature_F",
        "Wind_Chill(F)": "Wind_Chill_F",
        "Humidity(%)": "Humidity_pct",
        "Pressure(in)": "Pressure_in",
        "Visibility(mi)": "Visibility_mi",
        "Wind_Speed(mph)": "Wind_Speed_mph",
        "Precipitation(in)": "Precipitation_in",
    }
    df = df.rename(columns=numeric_map)
    for col in numeric_map.values():
        df[col] = pd.to_numeric(df[col], errors="coerce")

    # Drop End_Lat / End_Lng (100% null in raw source, documented in quality report)
    dropped_100pct_null_cols = []
    for c in ["End_Lat", "End_Lng"]:
        if c in df.columns and df[c].isna().all():
            dropped_100pct_null_cols.append(c)
            df = df.drop(columns=[c])

    # 5. Impute categorical missing values thoughtfully
    df["City"] = df["City"].fillna("Unknown")
    df["County"] = df["County"].fillna("Unknown")
    df["State"] = df["State"].fillna("Unknown")
    df["Country"] = df["Country"].fillna("US")
    df["Street"] = df["Street"].fillna("Unknown Street").str.slice(0, 185)
    df["Zipcode"] = df["Zipcode"].fillna("Unknown").str.slice(0, 28)
    df["Airport_Code"] = df["Airport_Code"].fillna("Unknown")
    tz_fallback = pd.Series(
        np.where(df["State"] == "CA", "US/Pacific", "US/Eastern"),
        index=df.index,
        dtype="string",
    )
    df["Timezone"] = df["Timezone"].fillna(tz_fallback)
    df["Wind_Direction"] = df["Wind_Direction"].fillna("Unknown")
    df["Weather_Condition"] = df["Weather_Condition"].fillna("Unknown")
    df["Description"] = df["Description"].fillna("")

    # Infer missing Sunrise_Sunset / Twilight from Start_Time hour if missing
    hour_series = df["Start_Time"].dt.hour
    inferred_day_night = pd.Series(
        np.where((hour_series >= 6) & (hour_series < 18), "Day", "Night"),
        index=df.index,
        dtype="string",
    )
    for tw_col in ["Sunrise_Sunset", "Civil_Twilight", "Nautical_Twilight", "Astronomical_Twilight"]:
        df[tw_col] = df[tw_col].fillna(inferred_day_night)

    # Fill any numeric edge nulls with median
    for col in ["Distance_mi", "Temperature_F", "Wind_Chill_F", "Humidity_pct", "Pressure_in", "Visibility_mi", "Wind_Speed_mph", "Precipitation_in"]:
        if df[col].isna().any():
            df[col] = df[col].fillna(df[col].median())

    # 6. Convert boolean road infrastructure columns to integer 0/1
    for col in BOOL_ROAD_COLS:
        df[col] = df[col].astype(bool).astype(int)

    # 7. Feature Engineering for Data Warehouse & OLAP
    duration_raw = (df["End_Time"] - df["Start_Time"]).dt.total_seconds() / 60.0
    negative_durations = int((duration_raw < 0).sum())
    duration_clean = duration_raw.where(duration_raw >= 0, np.nan)
    median_dur = float(duration_clean.median())
    df["Duration_Minutes"] = duration_clean.fillna(median_dur).round(2)

    # Cap extreme duration outliers (> 720 mins = 12h) in an analytical column while preserving Duration_Minutes
    p99_dur = float(df["Duration_Minutes"].quantile(0.99))
    df["Road_Category"] = df["Street"].map(classify_road_category)
    df["Weather_Group"] = df["Weather_Condition"].map(classify_weather_group)

    df["Temp_Level"] = pd.cut(
        df["Temperature_F"],
        bins=[-np.inf, 45, 65, 80, np.inf],
        labels=["Cold (<45F)", "Mild (45-65F)", "Warm (65-80F)", "Hot (>80F)"],
    ).astype(str)

    df["Humidity_Level"] = pd.cut(
        df["Humidity_pct"],
        bins=[-np.inf, 40, 70, np.inf],
        labels=["Low (<40%)", "Moderate (40-70%)", "High (>70%)"],
    ).astype(str)

    df["Visibility_Level"] = pd.cut(
        df["Visibility_mi"],
        bins=[-np.inf, 2, 5, 9, np.inf],
        labels=["Very Low (<2 mi)", "Low (2-5 mi)", "Moderate (5-9 mi)", "Clear (>=9 mi)"],
    ).astype(str)

    df["Wind_Level"] = pd.cut(
        df["Wind_Speed_mph"],
        bins=[-np.inf, 5, 15, np.inf],
        labels=["Calm (<5 mph)", "Breezy (5-15 mph)", "Windy (>15 mph)"],
    ).astype(str)

    df["Precip_Level"] = np.where(
        df["Precipitation_in"] <= 0,
        "None (0 in)",
        np.where(df["Precipitation_in"] <= 0.1, "Light (<=0.1 in)", "Moderate/Heavy (>0.1 in)"),
    )

    dow = df["Start_Time"].dt.dayofweek  # 0=Mon .. 6=Sun
    df["Is_Weekend"] = (dow >= 5).astype(int)
    df["Is_Rush_Hour"] = (
        ((dow < 5) & (((hour_series >= 7) & (hour_series <= 9)) | ((hour_series >= 16) & (hour_series <= 18))))
    ).astype(int)

    df["Period_Of_Day"] = np.select(
        [hour_series < 6, hour_series < 12, hour_series < 18],
        ["Rạng sáng (00-05h)", "Buổi sáng (06-11h)", "Buổi chiều (12-17h)"],
        default="Buổi tối (18-23h)",
    )

    # Update missing report AFTER cleaning
    missing_after_map = {c: int(df[c].isna().sum()) for c in df.columns}
    missing_report["Action_Taken"] = missing_report["Column_Name"].map(
        lambda c: (
            "Loại bỏ khỏi bảng phân tích (100% NULL ở nguồn)"
            if c in dropped_100pct_null_cols
            else ("Chuẩn hóa & điền 'Unknown' / suy diễn hợp lệ" if missing_before[c] > 0 else "Hợp lệ & chuẩn hóa kiểu dữ liệu")
        )
    )
    missing_report["Missing_After"] = missing_report["Column_Name"].map(
        lambda c: 0 if c in dropped_100pct_null_cols else missing_after_map.get(numeric_map.get(c, c), 0)
    )
    missing_report = missing_report.sort_values(by="Missing_Before", ascending=False)
    missing_report.to_csv(MISSING_CSV, index=False, encoding="utf-8-sig")

    # Export cleaned CSV
    df.to_csv(CLEAN_CSV, index=False, encoding="utf-8", date_format="%Y-%m-%d %H:%M:%S")

    summary = {
        "initial_rows": int(initial_rows),
        "initial_cols": int(initial_cols),
        "final_rows": int(len(df)),
        "final_cols": int(df.shape[1]),
        "exact_duplicates_removed": exact_dups,
        "id_duplicates_removed": id_dups,
        "invalid_start_time_removed": invalid_start,
        "negative_durations_fixed": negative_durations,
        "dropped_100pct_null_columns": dropped_100pct_null_cols,
        "duration_median_minutes": round(median_dur, 2),
        "duration_p99_minutes": round(p99_dur, 2),
        "missing_columns_before": missing_report[missing_report["Missing_Before"] > 0].to_dict(orient="records"),
        "weather_group_distribution": {str(k): int(v) for k, v in df["Weather_Group"].value_counts().to_dict().items()},
        "road_category_distribution": {str(k): int(v) for k, v in df["Road_Category"].value_counts().to_dict().items()},
    }
    SUMMARY_JSON.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[ETL] Success! Final shape: {df.shape}")
    print(f"[ETL] Saved cleaned CSV -> {CLEAN_CSV}")
    print(f"[ETL] Saved missing report -> {MISSING_CSV}")
    print(f"[ETL] Saved ETL quality summary -> {SUMMARY_JSON}")


if __name__ == "__main__":
    main()
