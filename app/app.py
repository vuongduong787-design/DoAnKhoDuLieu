import json
import time
from pathlib import Path
import joblib
import numpy as np
import pandas as pd
import pymysql
from pymysql.cursors import DictCursor
from flask import Flask, jsonify, render_template, request

BASE_DIR = Path(__file__).resolve().parent.parent
PROC_DIR = BASE_DIR / "data" / "processed"
MODELS_DIR = BASE_DIR / "models"

app = Flask(__name__, template_folder="templates", static_folder="static")

MYSQL_CONFIG = {
    "host": "127.0.0.1",
    "port": 3306,
    "user": "root",
    "password": "",
    "database": "DW_TrafficAccident",
    "charset": "utf8mb4",
    "cursorclass": DictCursor,
    "connect_timeout": 2,
}

_MODEL_CACHE = None
_DF_FALLBACK = None
_OLAP_CACHE = {}


def get_mysql_conn():
    return pymysql.connect(**MYSQL_CONFIG)


def load_json_safe(path: Path, default=None):
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return default if default is not None else {}


def get_ml_model():
    global _MODEL_CACHE
    model_path = MODELS_DIR / "best_severity_model.joblib"
    if _MODEL_CACHE is None and model_path.exists():
        _MODEL_CACHE = joblib.load(model_path)
    return _MODEL_CACHE


def get_fallback_df() -> pd.DataFrame:
    global _DF_FALLBACK
    if _DF_FALLBACK is None:
        csv_path = PROC_DIR / "Accident_Cleaned.csv"
        df = pd.read_csv(csv_path)
        st = pd.to_datetime(df["Start_Time"], errors="coerce")
        df["YearNumber"] = st.dt.year
        df["QuarterNumber"] = st.dt.quarter
        df["MonthNumber"] = st.dt.month
        df["HourNumber"] = st.dt.hour
        df["DayOfWeekNumber"] = st.dt.day_of_week + 1
        dow_map = {
            1: "Thứ Hai", 2: "Thứ Ba", 3: "Thứ Tư", 4: "Thứ Năm",
            5: "Thứ Sáu", 6: "Thứ Bảy", 7: "Chủ Nhật",
        }
        df["DayOfWeekName"] = df["DayOfWeekNumber"].map(dow_map)
        _DF_FALLBACK = df
    return _DF_FALLBACK


def build_where_clause(args) -> tuple[str, list]:
    clauses = []
    params = []
    year = args.get("year", "all")
    state = args.get("state", "all")
    weather_group = args.get("weather_group", "all")
    road_cat = args.get("road_category", "all")

    if year and year != "all":
        clauses.append("d.YearNumber = %s")
        params.append(int(year))
    if state and state != "all":
        clauses.append("st.StateCode = %s")
        params.append(state)
    if weather_group and weather_group != "all":
        clauses.append("wg.WeatherGroupName = %s")
        params.append(weather_group)
    if road_cat and road_cat != "all":
        clauses.append("loc.RoadCategory = %s")
        params.append(road_cat)

    where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    return where_sql, params


@app.route("/")
def index():
    return render_template("index.html")


TABLE_CATALOG = {
    "StgAccident": {
        "group": "Staging",
        "grain": "1 dòng = 1 bản ghi tai nạn sau bước làm sạch Python ETL (99.999 dòng × 55 cột)",
        "purpose": "Vùng đệm trung gian lưu dữ liệu sạch từ CSV trước khi tách khóa sang các bảng Dimension và Fact.",
    },
    "FactAccident": {
        "group": "Galaxy Fact",
        "grain": "Grain chi tiết (Transaction Fact): 1 dòng = 1 sự kiện tai nạn giao thông duy nhất",
        "purpose": "Bảng Fact trung tâm liên kết 8 bảng chiều, lưu tọa độ và đầy đủ các độ đo (khoảng cách, thời lượng, nhiệt độ, độ ẩm, tầm nhìn...).",
    },
    "FactWeatherImpact": {
        "group": "Galaxy Fact",
        "grain": "Grain tổng hợp: Ngày (DateKey) × Thành phố (CityKey) × Nhóm thời tiết (WeatherGroupKey)",
        "purpose": "Bảng Fact chuyên đề phân tích tương quan giữa điều kiện khí tượng với tần suất và tỷ lệ tai nạn nghiêm trọng.",
    },
    "FactRoadSafety": {
        "group": "Galaxy Fact",
        "grain": "Grain tổng hợp: Quận/Hạt (CountyKey) × Hạ tầng (RoadFeatureKey) × Ánh sáng (EnvironmentKey) × Mức độ (SeverityKey)",
        "purpose": "Bảng Fact chuyên đề đánh giá rủi ro tại nút giao, đèn tín hiệu, vạch sang đường giữa ban ngày và ban đêm.",
    },
    "FactTrafficTime": {
        "group": "Galaxy Fact",
        "grain": "Grain tổng hợp: Ngày (DateKey) × Khung giờ tròn HH00 (TimeKey) × Quận/Hạt (CountyKey)",
        "purpose": "Bảng Fact chuyên đề phục vụ phân tích mật độ theo khung giờ, ma trận nhiệt 24h × 7 ngày và áp lực giờ cao điểm.",
    },
    "FactSeveritySummary": {
        "group": "Galaxy Fact",
        "grain": "Grain tổng hợp: Ngày (DateKey) × Bang (StateKey) × Nhóm thời tiết (WeatherGroupKey) × Hạ tầng (RoadFeatureKey) × Mức độ (SeverityKey)",
        "purpose": "Bảng Fact đối sánh đa chiều mức độ nghiêm trọng cấp vùng phục vụ báo cáo quản trị nhanh.",
    },
    "DimLocation": {
        "group": "Snowflake Địa lý (Tầng 1 - Lá)",
        "grain": "1 dòng = 1 tổ hợp Tuyến đường (Street) + Cấp đường (RoadCategory) + Zipcode + Mã sân bay tại một Thành phố",
        "purpose": "Lưu vị trí tuyến đường cụ thể và tham chiếu khóa ngoại CityKey lên bảng cha DimCity.",
    },
    "DimCity": {
        "group": "Snowflake Địa lý (Tầng 2)",
        "grain": "1 dòng = 1 Thành phố thuộc Quận/Hạt",
        "purpose": "Chuẩn hóa phân cấp Thành phố, tham chiếu khóa ngoại CountyKey lên bảng DimCounty (dùng chung cho FactWeatherImpact).",
    },
    "DimCounty": {
        "group": "Snowflake Địa lý (Tầng 3)",
        "grain": "1 dòng = 1 Quận/Hạt (County) thuộc Bang",
        "purpose": "Chuẩn hóa cấp Quận/Hạt, tham chiếu StateKey lên DimState (dùng chung cho FactRoadSafety & FactTrafficTime).",
    },
    "DimState": {
        "group": "Snowflake Địa lý (Tầng 4 - Gốc)",
        "grain": "1 dòng = 1 Bang tại Mỹ (CA, OH, WV)",
        "purpose": "Bảng gốc của nhánh phân cấp Snowflake Địa lý (dùng chung cho FactSeveritySummary).",
    },
    "DimWeather": {
        "group": "Snowflake Thời tiết (Tầng 1 - Lá)",
        "grain": "1 dòng = 1 tổ hợp Tình trạng thời tiết chi tiết + Ngưỡng nhiệt độ, độ ẩm, tốc độ gió, lượng mưa",
        "purpose": "Lưu trạng thái thời tiết chi tiết của sự kiện và tham chiếu WeatherGroupKey lên bảng cha DimWeatherGroup.",
    },
    "DimWeatherGroup": {
        "group": "Snowflake Thời tiết (Tầng 2 - Gốc)",
        "grain": "1 dòng = 1 Nhóm khí tượng chuẩn hóa (Quang đãng, Nhiều mây, Mưa, Sương mù, Tuyết/Băng, Giông gió...)",
        "purpose": "Bảng gốc nhánh Snowflake Thời tiết, phân loại mức độ rủi ro khí tượng và dùng chung cho nhiều bảng Fact.",
    },
    "DimDate": {
        "group": "Chiều dùng chung (Conformed)",
        "grain": "1 dòng = 1 Ngày lịch (DateKey dạng YYYYMMDD)",
        "purpose": "Chiều thời gian chuẩn dùng chung cho 4 bảng Fact, hỗ trợ Roll-up Năm → Quý → Tháng → Thứ / Cuối tuần.",
    },
    "DimTime": {
        "group": "Chiều dùng chung (Conformed)",
        "grain": "1 dòng = 1 mốc Giờ:Phút trong ngày (TimeKey dạng HHMM, từ 0 đến 2359)",
        "purpose": "Phân tích theo khung giờ trong ngày, buổi (Rạng sáng/Sáng/Chiều/Tối) và khung giờ cao điểm.",
    },
    "DimRoadFeature": {
        "group": "Chiều dùng chung (Conformed)",
        "grain": "1 dòng = 1 tổ hợp 13 thuộc tính hạ tầng đường bộ (Junction, Traffic_Signal, Crossing, Stop, Railway...)",
        "purpose": "Dùng chung cho FactAccident, FactRoadSafety và FactSeveritySummary để phân tích điểm xung đột hạ tầng.",
    },
    "DimEnvironment": {
        "group": "Chiều dùng chung (Conformed)",
        "grain": "1 dòng = 1 tổ hợp điều kiện Ánh sáng Ngày/Đêm, Chạng vạng (Twilight) & Mức tầm nhìn xa",
        "purpose": "Phân tích tác động của ánh sáng tự nhiên và tầm nhìn xa đến tai nạn.",
    },
    "DimSeverity": {
        "group": "Chiều dùng chung (Conformed)",
        "grain": "1 dòng = 1 cấp độ nghiêm trọng của tai nạn (1: Nhẹ → 4: Rất nghiêm trọng)",
        "purpose": "Chiều phân loại mức độ ảnh hưởng giao thông và là biến mục tiêu cho mô hình Machine Learning.",
    },
    "DimSource": {
        "group": "Chiều dùng chung (Conformed)",
        "grain": "1 dòng = 1 hệ thống nguồn thu thập dữ liệu cảm biến / API giao thông",
        "purpose": "Truy vết nguồn gốc bản ghi dữ liệu trong kho dữ liệu.",
    },
}

SCHEMA_RELATIONS = [
    # Snowflake Geography chain
    {"source": "DimLocation", "target": "DimCity", "fk": "CityKey", "kind": "snowflake"},
    {"source": "DimCity", "target": "DimCounty", "fk": "CountyKey", "kind": "snowflake"},
    {"source": "DimCounty", "target": "DimState", "fk": "StateKey", "kind": "snowflake"},
    # Snowflake Weather chain
    {"source": "DimWeather", "target": "DimWeatherGroup", "fk": "WeatherGroupKey", "kind": "snowflake"},
    # FactAccident links
    {"source": "FactAccident", "target": "DimDate", "fk": "DateKey", "kind": "fact"},
    {"source": "FactAccident", "target": "DimTime", "fk": "TimeKey", "kind": "fact"},
    {"source": "FactAccident", "target": "DimLocation", "fk": "LocationKey", "kind": "fact"},
    {"source": "FactAccident", "target": "DimWeather", "fk": "WeatherKey", "kind": "fact"},
    {"source": "FactAccident", "target": "DimRoadFeature", "fk": "RoadFeatureKey", "kind": "fact"},
    {"source": "FactAccident", "target": "DimEnvironment", "fk": "EnvironmentKey", "kind": "fact"},
    {"source": "FactAccident", "target": "DimSeverity", "fk": "SeverityKey", "kind": "fact"},
    {"source": "FactAccident", "target": "DimSource", "fk": "SourceKey", "kind": "fact"},
    # FactWeatherImpact links
    {"source": "FactWeatherImpact", "target": "DimDate", "fk": "DateKey", "kind": "fact"},
    {"source": "FactWeatherImpact", "target": "DimCity", "fk": "CityKey", "kind": "fact"},
    {"source": "FactWeatherImpact", "target": "DimWeatherGroup", "fk": "WeatherGroupKey", "kind": "fact"},
    # FactRoadSafety links
    {"source": "FactRoadSafety", "target": "DimCounty", "fk": "CountyKey", "kind": "fact"},
    {"source": "FactRoadSafety", "target": "DimRoadFeature", "fk": "RoadFeatureKey", "kind": "fact"},
    {"source": "FactRoadSafety", "target": "DimEnvironment", "fk": "EnvironmentKey", "kind": "fact"},
    {"source": "FactRoadSafety", "target": "DimSeverity", "fk": "SeverityKey", "kind": "fact"},
    # FactTrafficTime links
    {"source": "FactTrafficTime", "target": "DimDate", "fk": "DateKey", "kind": "fact"},
    {"source": "FactTrafficTime", "target": "DimTime", "fk": "TimeKey", "kind": "fact"},
    {"source": "FactTrafficTime", "target": "DimCounty", "fk": "CountyKey", "kind": "fact"},
    # FactSeveritySummary links
    {"source": "FactSeveritySummary", "target": "DimDate", "fk": "DateKey", "kind": "fact"},
    {"source": "FactSeveritySummary", "target": "DimState", "fk": "StateKey", "kind": "fact"},
    {"source": "FactSeveritySummary", "target": "DimWeatherGroup", "fk": "WeatherGroupKey", "kind": "fact"},
    {"source": "FactSeveritySummary", "target": "DimRoadFeature", "fk": "RoadFeatureKey", "kind": "fact"},
    {"source": "FactSeveritySummary", "target": "DimSeverity", "fk": "SeverityKey", "kind": "fact"},
]


@app.route("/api/architecture")
def api_architecture():
    etl_summary = load_json_safe(PROC_DIR / "etl_quality_summary.json", {})
    dw_audit = load_json_safe(PROC_DIR / "dw_audit_report.json", {})

    mysql_live = False
    live_tables = []
    try:
        conn = get_mysql_conn()
        with conn.cursor() as cur:
            cur.execute("SELECT VERSION() AS ver")
            ver = cur.fetchone()["ver"]
            mysql_live = True
            if dw_audit.get("tables"):
                for item in dw_audit["tables"]:
                    tname = item["table"]
                    cur.execute(f"SELECT COUNT(*) AS cnt FROM `{tname}`")
                    meta = TABLE_CATALOG.get(tname, {})
                    live_tables.append({
                        "table": tname,
                        "category": item["category"],
                        "group": meta.get("group", item["category"]),
                        "grain": meta.get("grain", ""),
                        "purpose": meta.get("purpose", ""),
                        "rows": int(cur.fetchone()["cnt"]),
                    })
        conn.close()
    except Exception as exc:
        ver = f"Offline ({exc})"
        for item in dw_audit.get("tables", []):
            meta = TABLE_CATALOG.get(item["table"], {})
            live_tables.append({
                **item,
                "group": meta.get("group", item["category"]),
                "grain": meta.get("grain", ""),
                "purpose": meta.get("purpose", ""),
            })

    return jsonify({
        "mysql_connected": mysql_live,
        "mysql_version": ver,
        "dw_audit": dw_audit,
        "tables": live_tables,
        "relations": SCHEMA_RELATIONS,
        "etl_summary": etl_summary,
    })


@app.route("/api/table/<table_name>")
def api_table_detail(table_name: str):
    if table_name not in TABLE_CATALOG:
        return jsonify({"ok": False, "error": "Bảng không tồn tại trong danh mục."}), 404

    meta = TABLE_CATALOG[table_name]
    try:
        conn = get_mysql_conn()
        with conn.cursor() as cur:
            cur.execute(f"SELECT COUNT(*) AS cnt FROM `{table_name}`")
            row_count = int(cur.fetchone()["cnt"])

            cur.execute(
                """
                SELECT
                    c.COLUMN_NAME AS col_name,
                    c.COLUMN_TYPE AS col_type,
                    c.IS_NULLABLE AS is_nullable,
                    c.COLUMN_KEY AS col_key,
                    k.REFERENCED_TABLE_NAME AS ref_table,
                    k.REFERENCED_COLUMN_NAME AS ref_col
                FROM INFORMATION_SCHEMA.COLUMNS c
                LEFT JOIN INFORMATION_SCHEMA.KEY_COLUMN_USAGE k
                    ON c.TABLE_SCHEMA = k.TABLE_SCHEMA
                   AND c.TABLE_NAME = k.TABLE_NAME
                   AND c.COLUMN_NAME = k.COLUMN_NAME
                   AND k.REFERENCED_TABLE_NAME IS NOT NULL
                WHERE c.TABLE_SCHEMA = 'DW_TrafficAccident'
                  AND c.TABLE_NAME = %s
                ORDER BY c.ORDINAL_POSITION
                """,
                (table_name,),
            )
            columns = cur.fetchall()

            cur.execute(f"SELECT * FROM `{table_name}` LIMIT 8")
            sample_rows = cur.fetchall()
            # Format datetime/date values cleanly as strings
            formatted_rows = []
            for r in sample_rows:
                formatted_rows.append({k: (str(v) if v is not None else None) for k, v in r.items()})
            sample_cols = list(sample_rows[0].keys()) if sample_rows else [c["col_name"] for c in columns]
        conn.close()

        return jsonify({
            "ok": True,
            "table": table_name,
            "group": meta["group"],
            "grain": meta["grain"],
            "purpose": meta["purpose"],
            "rows": row_count,
            "columns": columns,
            "sample_columns": sample_cols,
            "sample_rows": formatted_rows,
        })
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc), "table": table_name, **meta}), 500


@app.route("/api/olap/dashboard")
def api_olap_dashboard():
    cache_key = (
        request.args.get("year", "all"),
        request.args.get("state", "all"),
        request.args.get("weather_group", "all"),
        request.args.get("road_category", "all"),
    )
    if cache_key in _OLAP_CACHE:
        return jsonify(_OLAP_CACHE[cache_key])

    where_sql, params = build_where_clause(request.args)
    base_joins = """
        FROM FactAccident fa
        JOIN DimDate d ON fa.DateKey = d.DateKey
        JOIN DimTime tm ON fa.TimeKey = tm.TimeKey
        JOIN DimLocation loc ON fa.LocationKey = loc.LocationKey
        JOIN DimCity ci ON loc.CityKey = ci.CityKey
        JOIN DimCounty co ON ci.CountyKey = co.CountyKey
        JOIN DimState st ON co.StateKey = st.StateKey
        JOIN DimWeather w ON fa.WeatherKey = w.WeatherKey
        JOIN DimWeatherGroup wg ON w.WeatherGroupKey = wg.WeatherGroupKey
        JOIN DimRoadFeature rf ON fa.RoadFeatureKey = rf.RoadFeatureKey
        JOIN DimEnvironment env ON fa.EnvironmentKey = env.EnvironmentKey
        JOIN DimSeverity sv ON fa.SeverityKey = sv.SeverityKey
    """

    try:
        t0 = time.perf_counter()
        conn = get_mysql_conn()
        with conn.cursor() as cur:
            # 1. KPIs
            cur.execute(
                f"""
                SELECT
                    COALESCE(SUM(fa.AccidentCount), 0) AS total_accidents,
                    COALESCE(SUM(CASE WHEN sv.SeverityValue >= 3 THEN 1 ELSE 0 END), 0) AS severe_accidents,
                    ROUND(COALESCE(AVG(sv.SeverityValue), 0), 3) AS avg_severity,
                    ROUND(COALESCE(AVG(fa.Duration_Minutes), 0), 2) AS avg_duration,
                    ROUND(COALESCE(AVG(fa.Distance_mi), 0), 3) AS avg_distance,
                    COUNT(DISTINCT ci.CityKey) AS total_cities,
                    COUNT(DISTINCT co.CountyKey) AS total_counties
                {base_joins}
                {where_sql}
                """,
                params,
            )
            kpis = cur.fetchone()

            # 2. Monthly trend
            cur.execute(
                f"""
                SELECT
                    CONCAT(d.YearNumber, '-', LPAD(d.MonthNumber, 2, '0')) AS ym,
                    SUM(fa.AccidentCount) AS total_accidents,
                    SUM(CASE WHEN sv.SeverityValue >= 3 THEN 1 ELSE 0 END) AS severe_accidents,
                    ROUND(SUM(CASE WHEN sv.SeverityValue >= 3 THEN 1 ELSE 0 END) * 100.0 / SUM(fa.AccidentCount), 2) AS severe_pct
                {base_joins}
                {where_sql}
                GROUP BY d.YearNumber, d.MonthNumber
                ORDER BY d.YearNumber, d.MonthNumber
                """,
                params,
            )
            monthly = cur.fetchall()

            # 3. Heatmap DayOfWeek x Hour
            cur.execute(
                f"""
                SELECT
                    d.DayOfWeekNumber AS dow_num,
                    d.DayOfWeekName AS dow_name,
                    tm.HourNumber AS hr,
                    SUM(fa.AccidentCount) AS total_accidents
                {base_joins}
                {where_sql}
                GROUP BY d.DayOfWeekNumber, d.DayOfWeekName, tm.HourNumber
                ORDER BY d.DayOfWeekNumber, tm.HourNumber
                """,
                params,
            )
            heatmap = cur.fetchall()

            # 4. Top 12 Cities (Snowflake Drill-Down)
            cur.execute(
                f"""
                SELECT
                    st.StateCode AS state_code,
                    co.CountyName AS county_name,
                    ci.CityName AS city_name,
                    SUM(fa.AccidentCount) AS total_accidents,
                    ROUND(AVG(sv.SeverityValue), 2) AS avg_severity,
                    ROUND(SUM(CASE WHEN sv.SeverityValue >= 3 THEN 1 ELSE 0 END) * 100.0 / SUM(fa.AccidentCount), 1) AS severe_pct
                {base_joins}
                {where_sql}
                GROUP BY st.StateCode, co.CountyName, ci.CityName
                ORDER BY total_accidents DESC
                LIMIT 12
                """,
                params,
            )
            top_cities = cur.fetchall()

            # 5. Period of Day
            cur.execute(
                f"""
                SELECT
                    tm.PeriodOfDay AS period_name,
                    SUM(fa.AccidentCount) AS total_accidents,
                    ROUND(SUM(CASE WHEN sv.SeverityValue >= 3 THEN 1 ELSE 0 END) * 100.0 / SUM(fa.AccidentCount), 1) AS severe_pct
                {base_joins}
                {where_sql}
                GROUP BY tm.PeriodOfDay
                ORDER BY MIN(tm.HourNumber)
                """,
                params,
            )
            periods = cur.fetchall()

            # 6. Weather Group Analysis
            cur.execute(
                f"""
                SELECT
                    wg.WeatherGroupName AS weather_group,
                    wg.RiskLevel AS risk_level,
                    SUM(fa.AccidentCount) AS total_accidents,
                    ROUND(SUM(CASE WHEN sv.SeverityValue >= 3 THEN 1 ELSE 0 END) * 100.0 / SUM(fa.AccidentCount), 2) AS severe_pct,
                    ROUND(AVG(fa.Visibility_mi), 2) AS avg_visibility,
                    ROUND(AVG(fa.Duration_Minutes), 1) AS avg_duration
                {base_joins}
                {where_sql}
                GROUP BY wg.WeatherGroupName, wg.RiskLevel
                ORDER BY total_accidents DESC
                """,
                params,
            )
            weather_stats = cur.fetchall()

            # 7. Road Category x Severity stacked breakdown
            cur.execute(
                f"""
                SELECT
                    loc.RoadCategory AS road_category,
                    SUM(fa.AccidentCount) AS total_accidents,
                    SUM(CASE WHEN sv.SeverityValue = 1 THEN 1 ELSE 0 END) AS sev1,
                    SUM(CASE WHEN sv.SeverityValue = 2 THEN 1 ELSE 0 END) AS sev2,
                    SUM(CASE WHEN sv.SeverityValue = 3 THEN 1 ELSE 0 END) AS sev3,
                    SUM(CASE WHEN sv.SeverityValue = 4 THEN 1 ELSE 0 END) AS sev4,
                    ROUND(SUM(CASE WHEN sv.SeverityValue >= 3 THEN 1 ELSE 0 END) * 100.0 / SUM(fa.AccidentCount), 2) AS severe_pct
                {base_joins}
                {where_sql}
                GROUP BY loc.RoadCategory
                ORDER BY total_accidents DESC
                """,
                params,
            )
            road_categories = cur.fetchall()

            # 8. Road Feature Infrastructure x Day/Night
            cur.execute(
                f"""
                SELECT
                    rf.PrimaryFeature AS road_feature,
                    SUM(CASE WHEN env.SunriseSunset = 'Day' THEN 1 ELSE 0 END) AS day_accidents,
                    SUM(CASE WHEN env.SunriseSunset = 'Night' THEN 1 ELSE 0 END) AS night_accidents,
                    SUM(fa.AccidentCount) AS total_accidents,
                    ROUND(SUM(CASE WHEN sv.SeverityValue >= 3 THEN 1 ELSE 0 END) * 100.0 / SUM(fa.AccidentCount), 2) AS severe_pct
                {base_joins}
                {where_sql}
                GROUP BY rf.PrimaryFeature
                ORDER BY total_accidents DESC
                """,
                params,
            )
            road_features = cur.fetchall()

            # 9. Visibility Level
            cur.execute(
                f"""
                SELECT
                    env.VisibilityLevel AS visibility_level,
                    SUM(fa.AccidentCount) AS total_accidents,
                    ROUND(SUM(CASE WHEN sv.SeverityValue >= 3 THEN 1 ELSE 0 END) * 100.0 / SUM(fa.AccidentCount), 2) AS severe_pct
                {base_joins}
                {where_sql}
                GROUP BY env.VisibilityLevel
                ORDER BY total_accidents DESC
                """,
                params,
            )
            visibility_stats = cur.fetchall()

        conn.close()
        exec_ms = round((time.perf_counter() - t0) * 1000, 1)
        payload = {
            "source": "MySQL Live (DW_TrafficAccident)",
            "exec_ms": exec_ms,
            "kpis": kpis,
            "monthly": monthly,
            "heatmap": heatmap,
            "top_cities": top_cities,
            "periods": periods,
            "weather_stats": weather_stats,
            "road_categories": road_categories,
            "road_features": road_features,
            "visibility_stats": visibility_stats,
        }
        _OLAP_CACHE[cache_key] = payload
        return jsonify(payload)
    except Exception as exc:
        # Seamless fallback to Pandas cleaned dataset if MySQL is offline
        df = get_fallback_df().copy()
        year = request.args.get("year", "all")
        state = request.args.get("state", "all")
        wg = request.args.get("weather_group", "all")
        rc = request.args.get("road_category", "all")
        if year != "all":
            df = df[df["YearNumber"] == int(year)]
        if state != "all":
            df = df[df["State"] == state]
        if wg != "all":
            df = df[df["Weather_Group"] == wg]
        if rc != "all":
            df = df[df["Road_Category"] == rc]

        total = int(len(df))
        severe = int((df["Severity"] >= 3).sum()) if total else 0
        kpis = {
            "total_accidents": total,
            "severe_accidents": severe,
            "avg_severity": round(float(df["Severity"].mean()), 3) if total else 0,
            "avg_duration": round(float(df["Duration_Minutes"].mean()), 2) if total else 0,
            "avg_distance": round(float(df["Distance_mi"].mean()), 3) if total else 0,
            "total_cities": int(df["City"].nunique()),
            "total_counties": int(df["County"].nunique()),
        }
        return jsonify({
            "source": f"CSV Cache Fallback ({exc})",
            "exec_ms": 0,
            "kpis": kpis,
            "monthly": [],
            "heatmap": [],
            "top_cities": [],
            "periods": [],
            "weather_stats": [],
            "road_categories": [],
            "road_features": [],
            "visibility_stats": [],
        })


PRESET_OLAP_QUERIES = {
    "q1_rollup": {
        "title": "1. [OLAP ROLLUP] Tổng hợp tai nạn đa cấp Năm → Quý → Tháng",
        "description": "Sử dụng toán tử GROUP BY ... WITH ROLLUP trên FactAccident và DimDate để tính tổng số vụ, tỷ lệ nghiêm trọng ở mọi cấp thời gian.",
        "sql": """SELECT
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
GROUP BY d.YearNumber, d.QuarterName, d.MonthNumber WITH ROLLUP;""",
    },
    "q2_snowflake_geo": {
        "title": "2. [Snowflake Drill-Down] Truy vấn xuyên nhánh phân cấp Bang → Quận/Hạt → Thành phố",
        "description": "Minh họa kết nối Snowflake 4 tầng: FactAccident → DimLocation → DimCity → DimCounty → DimState.",
        "sql": """SELECT
    st.StateCode,
    st.StateName AS Bang,
    co.CountyName AS QuanHat,
    ci.CityName AS ThanhPho,
    SUM(fa.AccidentCount) AS TongSoVu,
    ROUND(AVG(sv.SeverityValue), 3) AS MucDoNghiemTrongTB,
    ROUND(AVG(fa.Distance_mi), 3) AS QuangDuongTB_Dam,
    ROUND(AVG(fa.Duration_Minutes), 2) AS ThoiLuongTB_Phut
FROM FactAccident fa
JOIN DimLocation loc ON fa.LocationKey = loc.LocationKey
JOIN DimCity ci ON loc.CityKey = ci.CityKey
JOIN DimCounty co ON ci.CountyKey = co.CountyKey
JOIN DimState st ON co.StateKey = st.StateKey
JOIN DimSeverity sv ON fa.SeverityKey = sv.SeverityKey
GROUP BY st.StateCode, st.StateName, co.CountyName, ci.CityName
ORDER BY TongSoVu DESC
LIMIT 20;""",
    },
    "q3_galaxy_weather": {
        "title": "3. [Galaxy FactWeatherImpact] Phân tích rủi ro khí tượng trên nhánh Snowflake Thời tiết",
        "description": "Truy vấn trực tiếp trên bảng Fact chuyên đề FactWeatherImpact kết hợp DimWeatherGroup.",
        "sql": """SELECT
    wg.WeatherGroupName AS NhomThoiTiet,
    wg.RiskLevel AS MucRuiRo,
    SUM(fwi.TotalAccidents) AS TongSoVu,
    SUM(fwi.SevereAccidents) AS SoVuNghiemTrong,
    ROUND(SUM(fwi.SevereAccidents) * 100.0 / SUM(fwi.TotalAccidents), 2) AS TyLeNghiemTrong_Pct,
    ROUND(SUM(fwi.AvgVisibility_mi * fwi.TotalAccidents) / SUM(fwi.TotalAccidents), 2) AS TamNhinTB_Dam,
    ROUND(SUM(fwi.AvgDuration_Minutes * fwi.TotalAccidents) / SUM(fwi.TotalAccidents), 2) AS ThoiLuongTB_Phut
FROM FactWeatherImpact fwi
JOIN DimWeatherGroup wg ON fwi.WeatherGroupKey = wg.WeatherGroupKey
GROUP BY wg.WeatherGroupKey, wg.WeatherGroupName, wg.RiskLevel
ORDER BY TongSoVu DESC;""",
    },
    "q4_galaxy_road": {
        "title": "4. [Galaxy FactRoadSafety] Tương tác Hạ tầng Giao thông × Điều kiện Ngày/Đêm",
        "description": "Khai thác bảng FactRoadSafety kết hợp DimRoadFeature, DimEnvironment và DimSeverity.",
        "sql": """SELECT
    rf.PrimaryFeature AS DacDiemHaTang,
    env.SunriseSunset AS AnhSang,
    SUM(frs.TotalAccidents) AS TongSoVu,
    SUM(CASE WHEN sv.SeverityValue >= 3 THEN frs.TotalAccidents ELSE 0 END) AS SoVuNghiemTrong,
    ROUND(SUM(CASE WHEN sv.SeverityValue >= 3 THEN frs.TotalAccidents ELSE 0 END) * 100.0 / SUM(frs.TotalAccidents), 2) AS TyLeNghiemTrong_Pct,
    ROUND(SUM(frs.TotalDistance_mi) / SUM(frs.TotalAccidents), 3) AS QuangDuongTB_Dam
FROM FactRoadSafety frs
JOIN DimRoadFeature rf ON frs.RoadFeatureKey = rf.RoadFeatureKey
JOIN DimEnvironment env ON frs.EnvironmentKey = env.EnvironmentKey
JOIN DimSeverity sv ON frs.SeverityKey = sv.SeverityKey
GROUP BY rf.PrimaryFeature, env.SunriseSunset
ORDER BY TongSoVu DESC;""",
    },
    "q5_road_category": {
        "title": "5. [Slice & Dice] Đối sánh Mức độ Nghiêm trọng theo Cấp độ Tuyến đường (Road Category)",
        "description": "Làm rõ sự khác biệt rất lớn về tỷ lệ tai nạn nghiêm trọng (Severity 3-4) giữa Cao tốc liên bang (Interstate) và Đường nội đô.",
        "sql": """SELECT
    loc.RoadCategory AS CapTuyenDuong,
    SUM(fa.AccidentCount) AS TongSoVu,
    SUM(CASE WHEN sv.SeverityValue = 1 THEN 1 ELSE 0 END) AS Severity_1,
    SUM(CASE WHEN sv.SeverityValue = 2 THEN 1 ELSE 0 END) AS Severity_2,
    SUM(CASE WHEN sv.SeverityValue = 3 THEN 1 ELSE 0 END) AS Severity_3,
    SUM(CASE WHEN sv.SeverityValue = 4 THEN 1 ELSE 0 END) AS Severity_4,
    ROUND(SUM(CASE WHEN sv.SeverityValue >= 3 THEN 1 ELSE 0 END) * 100.0 / SUM(fa.AccidentCount), 2) AS TyLeNghiemTrong_Pct
FROM FactAccident fa
JOIN DimLocation loc ON fa.LocationKey = loc.LocationKey
JOIN DimSeverity sv ON fa.SeverityKey = sv.SeverityKey
GROUP BY loc.RoadCategory
ORDER BY TongSoVu DESC;""",
    },
    "q6_window_rank": {
        "title": "6. [OLAP Window Function] Xếp hạng Top 5 Thành phố điểm nóng trong từng Bang (DENSE_RANK)",
        "description": "Ứng dụng hàm cửa sổ DENSE_RANK() OVER (PARTITION BY StateName ...) trên nhánh Snowflake Địa lý.",
        "sql": """WITH CityStats AS (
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
SELECT StateName AS Bang, RankInState AS HangTrongBang, CityName AS ThanhPho, TotalAccidents AS TongSoVu, AvgSeverity AS MucDoTB
FROM CityStats
WHERE RankInState <= 5
ORDER BY StateName, RankInState;""",
    },
    "q7_drill_across": {
        "title": "7. [Galaxy Drill-Across] Kết hợp 2 bảng Fact (FactTrafficTime ⋈ FactWeatherImpact) qua DimDate",
        "description": "Truy vấn Drill-Across đặc trưng của Fact Constellation (Galaxy Schema): liên kết 2 bảng Fact khác độ mịn qua chiều dùng chung DimDate.",
        "sql": """WITH DailyTraffic AS (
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
    COUNT(DISTINCT d.DateKey) AS SoNgay,
    SUM(dt.DailyAccidents) AS TongSoVu,
    SUM(dt.DailyRushHourAccidents) AS SoVuGioCaoDiem,
    SUM(dbw.BadWeatherAccidents) AS SoVuThoiTietXau,
    ROUND(SUM(dbw.BadWeatherAccidents) * 100.0 / SUM(dt.DailyAccidents), 2) AS TyLeThoiTietXau_Pct
FROM DimDate d
JOIN DailyTraffic dt ON d.DateKey = dt.DateKey
JOIN DailyBadWeather dbw ON d.DateKey = dbw.DateKey
GROUP BY d.YearNumber, d.MonthNumber
ORDER BY d.YearNumber, d.MonthNumber;""",
    },
    "q8_reconcile": {
        "title": "8. [Kiểm định & Đối soát ETL] Đối chiếu tổng số vụ giữa Staging và cả 5 bảng Fact",
        "description": "Chứng minh tính toàn vẹn dữ liệu 100% sau quy trình ETL nạp vào toàn bộ chòm sao Fact Constellation.",
        "sql": """SELECT 'StgAccident (COUNT)' AS BangKiemDinh, COUNT(*) AS TongSoVu FROM StgAccident
UNION ALL
SELECT 'FactAccident (SUM AccidentCount)', SUM(AccidentCount) FROM FactAccident
UNION ALL
SELECT 'FactWeatherImpact (SUM TotalAccidents)', SUM(TotalAccidents) FROM FactWeatherImpact
UNION ALL
SELECT 'FactRoadSafety (SUM TotalAccidents)', SUM(TotalAccidents) FROM FactRoadSafety
UNION ALL
SELECT 'FactTrafficTime (SUM TotalAccidents)', SUM(TotalAccidents) FROM FactTrafficTime
UNION ALL
SELECT 'FactSeveritySummary (SUM AccidentCount)', SUM(AccidentCount) FROM FactSeveritySummary;""",
    },
}


@app.route("/api/olap/queries")
def api_olap_queries_list():
    items = [
        {"id": qid, "title": info["title"], "description": info["description"], "sql": info["sql"]}
        for qid, info in PRESET_OLAP_QUERIES.items()
    ]
    return jsonify({"queries": items})


@app.route("/api/olap/run_query", methods=["POST"])
def api_olap_run_query():
    payload = request.get_json(silent=True) or {}
    qid = payload.get("query_id", "q1_rollup")
    info = PRESET_OLAP_QUERIES.get(qid)
    if not info:
        return jsonify({"ok": False, "error": "Không tìm thấy mã truy vấn."}), 400

    try:
        t0 = time.perf_counter()
        conn = get_mysql_conn()
        with conn.cursor() as cur:
            cur.execute(info["sql"])
            rows = cur.fetchall()
        conn.close()
        exec_ms = round((time.perf_counter() - t0) * 1000, 2)
        columns = list(rows[0].keys()) if rows else []
        return jsonify({
            "ok": True,
            "title": info["title"],
            "description": info["description"],
            "sql": info["sql"],
            "exec_ms": exec_ms,
            "row_count": len(rows),
            "columns": columns,
            "rows": rows[:150],
        })
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc), "sql": info["sql"]}), 500


@app.route("/api/ml/metrics")
def api_ml_metrics():
    metrics = load_json_safe(MODELS_DIR / "ml_metrics.json", {})
    return jsonify(metrics)


@app.route("/api/ml/insights")
def api_ml_insights():
    insights = load_json_safe(MODELS_DIR / "ml_hotspot_causes.json", {})
    return jsonify(insights)


@app.route("/api/ml/predict", methods=["POST"])
def api_ml_predict():
    model = get_ml_model()
    if model is None:
        return jsonify({"ok": False, "error": "Mô hình ML chưa được huấn luyện."}), 500

    p = request.get_json(silent=True) or {}
    hour = int(p.get("HourNumber", 17))
    dow = int(p.get("DayOfWeek", 3))
    month = int(p.get("MonthNumber", 11))
    is_weekend = 1 if dow >= 6 else 0
    is_rush = 1 if (dow <= 5 and ((7 <= hour <= 9) or (16 <= hour <= 18))) else 0

    row = {
        "HourNumber": hour,
        "DayOfWeek": dow,
        "MonthNumber": month,
        "Is_Weekend": is_weekend,
        "Is_Rush_Hour": is_rush,
        "Distance_mi": float(p.get("Distance_mi", 0.5)),
        "Temperature_F": float(p.get("Temperature_F", 62.0)),
        "Humidity_pct": float(p.get("Humidity_pct", 65.0)),
        "Pressure_in": float(p.get("Pressure_in", 29.92)),
        "Visibility_mi": float(p.get("Visibility_mi", 10.0)),
        "Wind_Speed_mph": float(p.get("Wind_Speed_mph", 7.0)),
        "Precipitation_in": float(p.get("Precipitation_in", 0.0)),
        "Junction": int(bool(p.get("Junction", False))),
        "Traffic_Signal": int(bool(p.get("Traffic_Signal", False))),
        "Crossing": int(bool(p.get("Crossing", False))),
        "Stop": int(bool(p.get("Stop", False))),
        "Railway": int(bool(p.get("Railway", False))),
        "Station": int(bool(p.get("Station", False))),
        "Amenity": int(bool(p.get("Amenity", False))),
        "Road_Category": str(p.get("Road_Category", "Interstate / Freeway")),
        "Weather_Group": str(p.get("Weather_Group", "Clear / Fair")),
        "Sunrise_Sunset": str(p.get("Sunrise_Sunset", "Day")),
        "State": str(p.get("State", "CA")),
    }

    X_input = pd.DataFrame([row])
    pred_class = int(model.predict(X_input)[0])
    proba = model.predict_proba(X_input)[0]
    classes = [int(c) for c in model.classes_]
    probs = [
        {"severity": cls, "probability": round(float(pr) * 100, 2)}
        for cls, pr in zip(classes, proba)
    ]
    confidence = next((item["probability"] for item in probs if item["severity"] == pred_class), 0.0)

    descriptions = {
        1: ("Mức độ 1 — Nhẹ (Minor)", "Tác động rất nhỏ đến dòng phương tiện, giải tỏa nhanh."),
        2: ("Mức độ 2 — Trung bình (Moderate)", "Ảnh hưởng cục bộ đến lưu thông, thường gặp trên đường nội đô / nút giao có đèn tín hiệu."),
        3: ("Mức độ 3 — Nghiêm trọng (Serious)", "Nguy cơ ùn tắc diện rộng, phổ biến trên các trục cao tốc liên bang (Interstate / Freeway)."),
        4: ("Mức độ 4 — Rất nghiêm trọng (Severe)", "Sự cố đặc biệt nghiêm trọng gây phong tỏa tuyến đường kéo dài."),
    }
    label_text, desc_text = descriptions.get(pred_class, (f"Mức độ {pred_class}", ""))

    return jsonify({
        "ok": True,
        "predicted_severity": pred_class,
        "label": label_text,
        "description": desc_text,
        "confidence": confidence,
        "probabilities": probs,
        "derived": {"Is_Weekend": is_weekend, "Is_Rush_Hour": is_rush},
    })


def _warm_cache():
    try:
        with app.test_request_context("/api/olap/dashboard"):
            api_olap_dashboard()
        get_ml_model()
    except Exception:
        pass


if __name__ == "__main__":
    import threading
    threading.Thread(target=_warm_cache, daemon=True).start()
    app.run(host="127.0.0.1", port=5000, debug=False)
