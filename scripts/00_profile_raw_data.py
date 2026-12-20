import json
from pathlib import Path
import pandas as pd

BASE_DIR = Path(__file__).resolve().parent.parent
RAW_FILE = BASE_DIR / "data" / "raw" / "AccidentCleanedExel.xlsx"
OUT_JSON = BASE_DIR / "data" / "raw" / "profile_summary.json"

def main():
    print(f"Reading {RAW_FILE} ...")
    xls = pd.ExcelFile(RAW_FILE)
    print("Sheets:", xls.sheet_names)
    df = pd.read_excel(RAW_FILE, sheet_name=xls.sheet_names[0])
    print("Shape:", df.shape)

    summary = {
        "sheets": xls.sheet_names,
        "rows": int(df.shape[0]),
        "cols": int(df.shape[1]),
        "columns": [],
    }
    for col in df.columns:
        s = df[col]
        null_cnt = int(s.isna().sum())
        nunique = int(s.nunique(dropna=True))
        samples = [str(v) for v in s.dropna().unique()[:5]]
        summary["columns"].append({
            "name": str(col),
            "dtype": str(s.dtype),
            "null_count": null_cnt,
            "null_pct": round(null_cnt / len(df) * 100, 2),
            "nunique": nunique,
            "samples": samples,
        })

    if "Severity" in df.columns:
        summary["severity_counts"] = {str(k): int(v) for k, v in df["Severity"].value_counts(dropna=False).to_dict().items()}
    if "State" in df.columns:
        summary["top_states"] = {str(k): int(v) for k, v in df["State"].value_counts(dropna=False).head(10).to_dict().items()}
    if "Start_Time" in df.columns:
        st = pd.to_datetime(df["Start_Time"], errors="coerce")
        summary["start_time_min"] = str(st.min())
        summary["start_time_max"] = str(st.max())
        summary["years"] = {str(k): int(v) for k, v in st.dt.year.value_counts(dropna=False).to_dict().items()}

    OUT_JSON.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Saved profile to {OUT_JSON}")

if __name__ == "__main__":
    main()
