import json
import time
from pathlib import Path
import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
)
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.tree import DecisionTreeClassifier

BASE_DIR = Path(__file__).resolve().parent.parent
CLEAN_CSV = BASE_DIR / "data" / "processed" / "Accident_Cleaned.csv"
MODELS_DIR = BASE_DIR / "models"
MODELS_DIR.mkdir(parents=True, exist_ok=True)

NUMERIC_FEATURES = [
    "HourNumber",
    "DayOfWeek",
    "MonthNumber",
    "Is_Weekend",
    "Is_Rush_Hour",
    "Distance_mi",
    "Temperature_F",
    "Humidity_pct",
    "Pressure_in",
    "Visibility_mi",
    "Wind_Speed_mph",
    "Precipitation_in",
    "Junction",
    "Traffic_Signal",
    "Crossing",
    "Stop",
    "Railway",
    "Station",
    "Amenity",
]

CATEGORICAL_FEATURES = [
    "Road_Category",
    "Weather_Group",
    "Sunrise_Sunset",
    "State",
]

FEATURE_LABELS_VI = {
    "Road_Category": "Cấp tuyến đường (Road Category)",
    "Traffic_Signal": "Đèn tín hiệu giao thông (Traffic Signal)",
    "Distance_mi": "Quãng đường ảnh hưởng (Distance mi)",
    "HourNumber": "Khung giờ xảy ra (Hour of Day)",
    "Crossing": "Vạch sang đường (Crossing)",
    "Junction": "Nút giao / Giao lộ (Junction)",
    "Temperature_F": "Nhiệt độ (Temperature °F)",
    "Pressure_in": "Áp suất khí quyển (Pressure in)",
    "Humidity_pct": "Độ ẩm (Humidity %)",
    "Wind_Speed_mph": "Tốc độ gió (Wind Speed mph)",
    "DayOfWeek": "Thứ trong tuần (Day of Week)",
    "Stop": "Biển báo dừng (Stop Sign)",
    "MonthNumber": "Tháng trong năm (Month)",
    "Is_Weekend": "Cuối tuần (Weekend)",
    "Sunrise_Sunset": "Điều kiện Ngày/Đêm (Day/Night)",
    "Visibility_mi": "Tầm nhìn xa (Visibility mi)",
    "Weather_Group": "Nhóm thời tiết (Weather Group)",
    "Is_Rush_Hour": "Giờ cao điểm (Rush Hour)",
    "State": "Bang (State)",
    "Station": "Gần trạm dừng (Station)",
    "Amenity": "Khu tiện ích (Amenity)",
    "Precipitation_in": "Lượng mưa (Precipitation in)",
    "Railway": "Giao cắt đường sắt (Railway)",
}


def load_training_dataframe() -> pd.DataFrame:
    df = pd.read_csv(CLEAN_CSV)
    st = pd.to_datetime(df["Start_Time"], errors="coerce")
    df["HourNumber"] = st.dt.hour.astype(int)
    df["DayOfWeek"] = (st.dt.day_of_week + 1).astype(int)
    df["MonthNumber"] = st.dt.month.astype(int)
    return df


def aggregate_rf_feature_importances(rf_pipeline: Pipeline) -> list[dict]:
    pre: ColumnTransformer = rf_pipeline.named_steps["preprocessor"]
    clf: RandomForestClassifier = rf_pipeline.named_steps["classifier"]
    feature_names = pre.get_feature_names_out()
    importances = clf.feature_importances_

    grouped: dict[str, float] = {}
    for raw_name, imp in zip(feature_names, importances):
        clean = raw_name.split("__", 1)[-1]
        matched_base = clean
        for cat in CATEGORICAL_FEATURES:
            if clean.startswith(cat + "_"):
                matched_base = cat
                break
        grouped[matched_base] = grouped.get(matched_base, 0.0) + float(imp)

    total = sum(grouped.values()) or 1.0
    ranked = sorted(grouped.items(), key=lambda kv: kv[1], reverse=True)
    return [
        {
            "feature": feat,
            "label": FEATURE_LABELS_VI.get(feat, feat),
            "importance": round(val / total, 4),
            "importance_pct": round(val / total * 100.0, 2),
        }
        for feat, val in ranked
    ]


def main():
    print("[ML] Loading Data Warehouse dataset for Severity prediction...")
    df = load_training_dataframe()

    # Note: Duration_Minutes and End_Time are intentionally excluded to prevent Data Leakage
    all_features = NUMERIC_FEATURES + CATEGORICAL_FEATURES
    X = df[all_features].copy()
    y = df["Severity"].astype(int).copy()

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.20, random_state=42, stratify=y
    )
    print(f"[ML] Train size: {len(X_train):,} | Test size: {len(X_test):,}")

    preprocessor_scaled = ColumnTransformer(
        transformers=[
            ("num", StandardScaler(), NUMERIC_FEATURES),
            ("cat", OneHotEncoder(handle_unknown="ignore", sparse_output=False), CATEGORICAL_FEATURES),
        ]
    )
    preprocessor_tree = ColumnTransformer(
        transformers=[
            ("num", "passthrough", NUMERIC_FEATURES),
            ("cat", OneHotEncoder(handle_unknown="ignore", sparse_output=False), CATEGORICAL_FEATURES),
        ]
    )

    candidate_models = [
        (
            "Logistic Regression",
            Pipeline([
                ("preprocessor", preprocessor_scaled),
                ("classifier", LogisticRegression(max_iter=600)),
            ]),
        ),
        (
            "Decision Tree",
            Pipeline([
                ("preprocessor", preprocessor_tree),
                ("classifier", DecisionTreeClassifier(max_depth=12, min_samples_leaf=20, random_state=42)),
            ]),
        ),
        (
            "Random Forest",
            Pipeline([
                ("preprocessor", preprocessor_tree),
                ("classifier", RandomForestClassifier(
                    n_estimators=120,
                    max_depth=18,
                    min_samples_leaf=8,
                    n_jobs=-1,
                    random_state=42,
                )),
            ]),
        ),
        (
            "Gradient Boosting (HistGBM)",
            Pipeline([
                ("preprocessor", preprocessor_tree),
                ("classifier", HistGradientBoostingClassifier(
                    max_iter=160,
                    max_depth=10,
                    learning_rate=0.08,
                    random_state=42,
                )),
            ]),
        ),
    ]

    labels = sorted(y.unique().tolist())
    results = []
    trained_pipelines = {}

    for name, pipe in candidate_models:
        print(f"[ML] Training {name} ...")
        t0 = time.perf_counter()
        pipe.fit(X_train, y_train)
        train_sec = round(time.perf_counter() - t0, 2)

        y_pred = pipe.predict(X_test)
        acc = float(accuracy_score(y_test, y_pred))
        prec_w = float(precision_score(y_test, y_pred, average="weighted", zero_division=0))
        rec_w = float(recall_score(y_test, y_pred, average="weighted", zero_division=0))
        f1_w = float(f1_score(y_test, y_pred, average="weighted", zero_division=0))
        f1_m = float(f1_score(y_test, y_pred, average="macro", zero_division=0))
        cm = confusion_matrix(y_test, y_pred, labels=labels).tolist()
        cls_rep = classification_report(y_test, y_pred, labels=labels, output_dict=True, zero_division=0)

        per_class = []
        for lbl in labels:
            row = cls_rep.get(str(lbl), {})
            per_class.append({
                "severity": int(lbl),
                "precision": round(float(row.get("precision", 0.0)) * 100, 2),
                "recall": round(float(row.get("recall", 0.0)) * 100, 2),
                "f1": round(float(row.get("f1-score", 0.0)) * 100, 2),
                "support": int(row.get("support", 0)),
            })

        results.append({
            "model_name": name,
            "accuracy": round(acc * 100, 2),
            "precision_weighted": round(prec_w * 100, 2),
            "recall_weighted": round(rec_w * 100, 2),
            "f1_weighted": round(f1_w * 100, 2),
            "f1_macro": round(f1_m * 100, 2),
            "train_seconds": train_sec,
            "confusion_matrix": cm,
            "per_class": per_class,
        })
        trained_pipelines[name] = pipe
        print(f"     -> Accuracy: {acc*100:.2f}% | Weighted F1: {f1_w*100:.2f}% | Time: {train_sec}s")

    best_entry = max(results, key=lambda r: r["f1_weighted"])
    best_name = best_entry["model_name"]
    best_pipe = trained_pipelines[best_name]

    # Save best model & Random Forest feature importances
    joblib.dump(best_pipe, MODELS_DIR / "best_severity_model.joblib")
    rf_importances = aggregate_rf_feature_importances(trained_pipelines["Random Forest"])

    metadata = {
        "target": "Severity (Mức độ nghiêm trọng 1 - 4)",
        "total_samples": int(len(df)),
        "train_samples": int(len(X_train)),
        "test_samples": int(len(X_test)),
        "classes": [int(c) for c in labels],
        "class_distribution": {str(k): int(v) for k, v in y.value_counts().sort_index().to_dict().items()},
        "excluded_leakage_columns": ["Duration_Minutes", "End_Time"],
        "numeric_features": NUMERIC_FEATURES,
        "categorical_features": CATEGORICAL_FEATURES,
        "best_model": best_name,
        "best_accuracy": best_entry["accuracy"],
        "best_f1_weighted": best_entry["f1_weighted"],
        "models": results,
        "feature_importances": rf_importances,
    }
    out_path = MODELS_DIR / "ml_metrics.json"
    out_path.write_text(json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[ML] Best model: {best_name} (F1={best_entry['f1_weighted']}%, Acc={best_entry['accuracy']}%)")
    print(f"[ML] Saved model & metrics to {MODELS_DIR}")


if __name__ == "__main__":
    main()
