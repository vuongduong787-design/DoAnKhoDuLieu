import json
import time
from pathlib import Path
import pandas as pd
import pymysql

BASE_DIR = Path(__file__).resolve().parent.parent
CLEAN_CSV = BASE_DIR / "data" / "processed" / "Accident_Cleaned.csv"
DDL_SQL = BASE_DIR / "sql" / "01_schema_galaxy_snowflake.sql"
ETL_SQL = BASE_DIR / "sql" / "02_etl_load_warehouse.sql"
AUDIT_JSON = BASE_DIR / "data" / "processed" / "dw_audit_report.json"

MYSQL_CONFIG = {
    "host": "127.0.0.1",
    "port": 3306,
    "user": "root",
    "password": "",
    "charset": "utf8mb4",
    "autocommit": False,
}


def execute_sql_script(cursor, sql_text: str, label: str):
    statements = []
    current = []
    for line in sql_text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("--"):
            continue
        current.append(line)
        if stripped.endswith(";"):
            stmt = "\n".join(current).strip()
            if stmt[:-1].strip():
                statements.append(stmt[:-1].strip())
            current = []
    if current:
        rem = "\n".join(current).strip()
        if rem:
            statements.append(rem)

    print(f"[{label}] Executing {len(statements)} SQL statements...")
    for idx, stmt in enumerate(statements, start=1):
        t0 = time.perf_counter()
        cursor.execute(stmt)
        dt = time.perf_counter() - t0
        preview = " ".join(stmt.split()[:6])
        print(f"  ({idx}/{len(statements)}) {preview}... [{dt:.2f}s, rows={cursor.rowcount}]")


def main():
    t_start = time.perf_counter()
    print(f"[DW] Reading cleaned CSV: {CLEAN_CSV}")
    df = pd.read_csv(CLEAN_CSV, dtype={"ID": str, "Zipcode": str}, keep_default_na=True)
    # Replace NaN with None for PyMySQL
    df = df.astype(object).where(pd.notna(df), None)
    cols = list(df.columns)
    print(f"[DW] Loaded {len(df)} rows x {len(cols)} cols from CSV.")

    conn = pymysql.connect(**MYSQL_CONFIG)
    try:
        with conn.cursor() as cur:
            # 1. Create database and 17 tables
            execute_sql_script(cur, DDL_SQL.read_text(encoding="utf-8"), "DDL")
            conn.commit()

            # 2. Batch insert into StgAccident
            cur.execute("USE DW_TrafficAccident")
            placeholders = ", ".join(["%s"] * len(cols))
            col_names = ", ".join([f"`{c}`" for c in cols])
            insert_sql = f"INSERT INTO StgAccident ({col_names}) VALUES ({placeholders})"

            batch_size = 5000
            rows_data = [tuple(r) for r in df.itertuples(index=False, name=None)]
            print(f"[Staging] Inserting {len(rows_data)} rows in batches of {batch_size}...")
            t_stg = time.perf_counter()
            for start in range(0, len(rows_data), batch_size):
                batch = rows_data[start : start + batch_size]
                cur.executemany(insert_sql, batch)
                conn.commit()
            print(f"[Staging] Loaded {len(rows_data)} rows in {time.perf_counter() - t_stg:.2f}s")

            # 3. Run SQL ETL to populate 12 Dimensions + 5 Fact Tables
            execute_sql_script(cur, ETL_SQL.read_text(encoding="utf-8"), "ETL")
            conn.commit()

            # 4. Audit row counts & fact reconciliation
            tables = [
                ("StgAccident", "Staging"),
                ("DimState", "Snowflake - Geography"),
                ("DimCounty", "Snowflake - Geography"),
                ("DimCity", "Snowflake - Geography"),
                ("DimLocation", "Snowflake - Geography"),
                ("DimWeatherGroup", "Snowflake - Weather"),
                ("DimWeather", "Snowflake - Weather"),
                ("DimDate", "Shared Dimension"),
                ("DimTime", "Shared Dimension"),
                ("DimRoadFeature", "Shared Dimension"),
                ("DimEnvironment", "Shared Dimension"),
                ("DimSeverity", "Shared Dimension"),
                ("DimSource", "Shared Dimension"),
                ("FactAccident", "Galaxy Fact"),
                ("FactWeatherImpact", "Galaxy Fact"),
                ("FactRoadSafety", "Galaxy Fact"),
                ("FactTrafficTime", "Galaxy Fact"),
                ("FactSeveritySummary", "Galaxy Fact"),
            ]
            table_counts = []
            for tbl, role in tables:
                cur.execute(f"SELECT COUNT(*) FROM `{tbl}`")
                cnt = int(cur.fetchone()[0])
                table_counts.append({"table": tbl, "category": role, "rows": cnt})

            reconcile_queries = {
                "StgAccident_Rows": "SELECT COUNT(*) FROM StgAccident",
                "FactAccident_Sum": "SELECT COALESCE(SUM(AccidentCount), 0) FROM FactAccident",
                "FactWeatherImpact_Sum": "SELECT COALESCE(SUM(TotalAccidents), 0) FROM FactWeatherImpact",
                "FactRoadSafety_Sum": "SELECT COALESCE(SUM(TotalAccidents), 0) FROM FactRoadSafety",
                "FactTrafficTime_Sum": "SELECT COALESCE(SUM(TotalAccidents), 0) FROM FactTrafficTime",
                "FactSeveritySummary_Sum": "SELECT COALESCE(SUM(AccidentCount), 0) FROM FactSeveritySummary",
            }
            reconciliation = {}
            for key, q in reconcile_queries.items():
                cur.execute(q)
                reconciliation[key] = int(cur.fetchone()[0])

        all_match = len(set(reconciliation.values())) == 1
        audit = {
            "database": "DW_TrafficAccident",
            "architecture": "Fact Constellation (Galaxy Schema) + Snowflake Dimensions",
            "total_tables": len(tables),
            "build_seconds": round(time.perf_counter() - t_start, 2),
            "reconciliation_passed": all_match,
            "reconciliation": reconciliation,
            "tables": table_counts,
        }
        AUDIT_JSON.write_text(json.dumps(audit, indent=2, ensure_ascii=False), encoding="utf-8")
        print("\n[AUDIT] Table Row Counts:")
        for item in table_counts:
            print(f"  - {item['table']:22s} ({item['category']:22s}): {item['rows']:,}")
        print(f"[AUDIT] Reconciliation Passed: {all_match} -> {reconciliation}")
        print(f"[DW] Completed full Data Warehouse build in {audit['build_seconds']}s!")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
