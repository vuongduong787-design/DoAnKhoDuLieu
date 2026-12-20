import json
import re
import time
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_score
from sklearn.preprocessing import StandardScaler

BASE_DIR = Path(__file__).resolve().parent.parent
CLEAN_CSV = BASE_DIR / "data" / "processed" / "Accident_Cleaned.csv"
MODELS_DIR = BASE_DIR / "models"
MODELS_DIR.mkdir(parents=True, exist_ok=True)
OUT_JSON = MODELS_DIR / "ml_hotspot_causes.json"


def run_spatial_hotspot_clustering(df: pd.DataFrame) -> dict:
    """
    K-Means clustering on GPS coordinates (Start_Lat, Start_Lng)
    to automatically discover major geographic accident hotspots.
    """
    coords = df[["Start_Lat", "Start_Lng"]].to_numpy()
    k = 7
    km = KMeans(n_clusters=k, random_state=42, n_init=10)
    labels = km.fit_predict(coords)

    # Compute silhouette score on a stratified/random sample of 8,000 points for speed
    rng = np.random.default_rng(42)
    sample_idx = rng.choice(len(coords), size=min(8000, len(coords)), replace=False)
    sil_score = float(silhouette_score(coords[sample_idx], labels[sample_idx]))

    df_geo = df.copy()
    df_geo["geo_cluster"] = labels
    total = len(df_geo)

    clusters = []
    for cid in range(k):
        sub = df_geo[df_geo["geo_cluster"] == cid]
        cnt = int(len(sub))
        top_cities = sub["City"].value_counts().head(3).index.tolist()
        top_county = str(sub["County"].value_counts().index[0])
        state_code = str(sub["State"].value_counts().index[0])
        top_streets = sub["Street"].value_counts().head(3).index.tolist()
        severe_pct = round(float((sub["Severity"] >= 3).mean() * 100), 2)
        avg_sev = round(float(sub["Severity"].mean()), 2)
        avg_dur = round(float(sub["Duration_Minutes"].mean()), 1)

        region_name = f"Cụm {top_cities[0]} ({top_county}, {state_code})"
        if len(top_cities) >= 2:
            region_name = f"{top_cities[0]} – {top_cities[1]} ({state_code})"

        clusters.append({
            "cluster_id": int(cid),
            "region_name": region_name,
            "state": state_code,
            "top_county": top_county,
            "top_cities": top_cities,
            "top_streets": top_streets,
            "center_lat": round(float(km.cluster_centers_[cid][0]), 5),
            "center_lng": round(float(km.cluster_centers_[cid][1]), 5),
            "accident_count": cnt,
            "share_pct": round(cnt / total * 100, 2),
            "severe_pct": severe_pct,
            "avg_severity": avg_sev,
            "avg_duration_min": avg_dur,
        })

    clusters.sort(key=lambda x: x["accident_count"], reverse=True)
    for rank, item in enumerate(clusters, start=1):
        item["rank"] = rank

    # Sample 1,500 GPS points for interactive map overlay
    map_sample = df_geo.sample(n=min(1500, len(df_geo)), random_state=42)
    sample_points = [
        {
            "lat": round(float(r.Start_Lat), 4),
            "lng": round(float(r.Start_Lng), 4),
            "sev": int(r.Severity),
            "city": str(r.City),
            "street": str(r.Street),
        }
        for r in map_sample.itertuples()
    ]

    # Top 12 blackspot streets (normalize N/S/E/W direction to show corridor + exact directional street)
    street_corridor = (
        df["Street"]
        .astype(str)
        .str.replace(r"\s+(N|S|E|W|NB|SB|EB|WB)$", "", regex=True)
        .str.strip()
    )
    df_geo["Corridor"] = street_corridor
    top_corridors = []
    for corr, grp in df_geo.groupby("Corridor"):
        if len(grp) < 300:
            continue
        top_corridors.append({
            "corridor": str(corr),
            "road_category": str(grp["Road_Category"].mode().iloc[0]),
            "top_city": str(grp["City"].mode().iloc[0]),
            "accident_count": int(len(grp)),
            "share_pct": round(len(grp) / total * 100, 2),
            "severe_pct": round(float((grp["Severity"] >= 3).mean() * 100), 1),
            "avg_duration_min": round(float(grp["Duration_Minutes"].mean()), 1),
        })
    top_corridors.sort(key=lambda x: x["accident_count"], reverse=True)

    # Location type summary ("Ở chỗ mô trên mạng lưới giao thông?")
    desc_lower = df["Description"].fillna("").str.lower()
    at_exit_ramp = desc_lower.str.contains(r"\bexit\b|\bexits\b|\bramp\b", regex=True)
    location_zones = [
        {
            "zone": "Trục Cao tốc Liên bang (Interstate / Freeway)",
            "count": int((df["Road_Category"] == "Interstate / Freeway").sum()),
            "pct": round(float((df["Road_Category"] == "Interstate / Freeway").mean() * 100), 2),
            "severe_pct": round(float(df.loc[df["Road_Category"] == "Interstate / Freeway", "Severity"].ge(3).mean() * 100), 1),
        },
        {
            "zone": "Đoạn Lối ra / Nhập làn cao tốc (Exit / Ramp)",
            "count": int(at_exit_ramp.sum()),
            "pct": round(float(at_exit_ramp.mean() * 100), 2),
            "severe_pct": round(float(df.loc[at_exit_ramp, "Severity"].ge(3).mean() * 100), 1),
        },
        {
            "zone": "Đường Nội đô & Khu dân cư (Local Street / Road)",
            "count": int((df["Road_Category"] == "Local Street / Road").sum()),
            "pct": round(float((df["Road_Category"] == "Local Street / Road").mean() * 100), 2),
            "severe_pct": round(float(df.loc[df["Road_Category"] == "Local Street / Road", "Severity"].ge(3).mean() * 100), 1),
        },
        {
            "zone": "Quốc lộ & Tỉnh lộ (Highway / State Route)",
            "count": int((df["Road_Category"] == "Highway / State Route").sum()),
            "pct": round(float((df["Road_Category"] == "Highway / State Route").mean() * 100), 2),
            "severe_pct": round(float(df.loc[df["Road_Category"] == "Highway / State Route", "Severity"].ge(3).mean() * 100), 1),
        },
        {
            "zone": "Nút giao / Khu vực Đèn tín hiệu & Giao lộ",
            "count": int(((df["Junction"] == 1) | (df["Traffic_Signal"] == 1) | (df["Crossing"] == 1)).sum()),
            "pct": round(float(((df["Junction"] == 1) | (df["Traffic_Signal"] == 1) | (df["Crossing"] == 1)).mean() * 100), 2),
            "severe_pct": round(float(df.loc[(df["Junction"] == 1) | (df["Traffic_Signal"] == 1) | (df["Crossing"] == 1), "Severity"].ge(3).mean() * 100), 1),
        },
    ]

    return {
        "k_clusters": k,
        "silhouette_score": round(sil_score, 4),
        "clusters": clusters,
        "top_corridors": top_corridors[:12],
        "location_zones": location_zones,
        "sample_points": sample_points,
    }


def run_cause_and_factor_mining(df: pd.DataFrame) -> dict:
    """
    Combines:
    1) K-Means Behavioral/Environmental Cause Profile Clustering (5 clusters)
    2) Statistical & NLP Text Mining on 99,999 accident descriptions + environmental conditions
    """
    total = len(df)
    st = pd.to_datetime(df["Start_Time"], errors="coerce")
    df_c = df.copy()
    df_c["Hour"] = st.dt.hour
    df_c["Is_Freeway"] = (df_c["Road_Category"] == "Interstate / Freeway").astype(int)
    df_c["Is_Night"] = (df_c["Sunrise_Sunset"] == "Night").astype(int)
    df_c["Is_Adverse_Weather"] = df_c["Weather_Group"].isin(
        ["Rain / Drizzle", "Fog / Haze / Mist", "Snow / Ice", "Storm / Windy"]
    ).astype(int)
    df_c["Is_Low_Vis"] = (df_c["Visibility_mi"] < 5.0).astype(int)
    df_c["Has_Signal_Cross"] = ((df_c["Traffic_Signal"] == 1) | (df_c["Crossing"] == 1) | (df_c["Stop"] == 1)).astype(int)

    cluster_cols = [
        "Is_Freeway",
        "Is_Rush_Hour",
        "Is_Night",
        "Is_Adverse_Weather",
        "Is_Low_Vis",
        "Junction",
        "Has_Signal_Cross",
    ]
    scaler = StandardScaler()
    X_scaled = scaler.fit_transform(df_c[cluster_cols])

    km = KMeans(n_clusters=5, random_state=42, n_init=10)
    df_c["cause_cluster"] = km.fit_predict(X_scaled)

    raw_profiles = []
    used_names = set()
    for cid in range(5):
        sub = df_c[df_c["cause_cluster"] == cid]
        cnt = int(len(sub))
        means = sub[cluster_cols].mean().to_dict()

        # Assign accurate Vietnamese cluster interpretation from dominant centroid traits
        if means["Is_Adverse_Weather"] > 0.5 or means["Is_Low_Vis"] > 0.45:
            title = "Thời tiết xấu & Suy giảm tầm nhìn (Mưa / Sương mù)"
            mechanism = "Mặt đường trơn ướt do mưa, sương mù dày làm giảm tầm nhìn xa (< 5 dặm) và tăng quãng đường phanh."
        elif means["Has_Signal_Cross"] > 0.5:
            title = "Xung đột giao cắt tại Đèn tín hiệu & Ngã tư nội đô"
            mechanism = "Xung đột luồng phương tiện rẽ/đi thẳng và phanh gấp tại nút giao có đèn tín hiệu, vạch sang đường hoặc biển dừng."
        elif means["Junction"] > 0.5:
            title = "Xung đột chuyển làn tại Nút giao lập thể (Junction / Interchange)"
            mechanism = "Điểm nhập làn, tách làn và giao cắt khác mức trên trục cao tốc có mật độ xung đột vận tốc cao."
        elif means["Is_Night"] > 0.55:
            title = "Lưu thông Ban đêm & Rạng sáng (Hạn chế ánh sáng / Mệt mỏi)"
            mechanism = "Tầm quan sát hạn chế vào ban đêm, tốc độ lưu thông cao khi đường vắng dễ dẫn đến va chạm nghiêm trọng."
        elif means["Is_Rush_Hour"] > 0.5:
            title = "Áp lực mật độ Giờ cao điểm (Đi làm 7–9h & Tan tầm 16–18h)"
            mechanism = "Lưu lượng phương tiện vượt ngưỡng thiết kế vào giờ cao điểm gây bám đuôi gần và va chạm dây chuyền."
        elif means["Is_Freeway"] > 0.5:
            title = "Va chạm tốc độ cao trên Trục Cao tốc ban ngày"
            mechanism = "Mật độ xe tải và ô tô con lưu thông tốc độ cao trên các tuyến Interstate/Freeway, chủ yếu gần lối ra (Exit)."
        else:
            title = "Áp lực mật độ lưu thông Ban ngày & Giờ cao điểm trên Trục chính"
            mechanism = "Lưu lượng phương tiện dày đặc ban ngày (46,9% trên cao tốc, 30,4% giờ cao điểm) gây bám đuôi gần và va chạm khi chuyển làn."

        if title in used_names:
            title = f"{title} (Nhóm {cid + 1})"
        used_names.add(title)

        raw_profiles.append({
            "cluster_id": int(cid),
            "cause_group": title,
            "mechanism": mechanism,
            "count": cnt,
            "share_pct": round(cnt / total * 100, 2),
            "severe_pct": round(float((sub["Severity"] >= 3).mean() * 100), 1),
            "avg_severity": round(float(sub["Severity"].mean()), 2),
            "avg_duration_min": round(float(sub["Duration_Minutes"].mean()), 1),
            "freeway_pct": round(means["Is_Freeway"] * 100, 1),
            "rush_hour_pct": round(means["Is_Rush_Hour"] * 100, 1),
            "night_pct": round(means["Is_Night"] * 100, 1),
            "adverse_weather_pct": round(means["Is_Adverse_Weather"] * 100, 1),
        })

    raw_profiles.sort(key=lambda x: x["count"], reverse=True)
    for idx, p in enumerate(raw_profiles, start=1):
        p["rank"] = idx

    # 2) Factor & Incident Pattern Statistics (combining Environmental/Temporal Factors + NLP on Description)
    desc = df_c["Description"].fillna("").str.lower()

    factor_definitions = [
        (
            "Xung đột tại Lối ra / Nhập làn cao tốc (Exit / Ramp)",
            "Vị trí & Hạ tầng",
            desc.str.contains(r"\bexit\b|\bexits\b|\bramp\b", regex=True),
        ),
        (
            "Mật độ cao trên Trục Cao tốc (Interstate / Freeway)",
            "Vị trí & Hạ tầng",
            df_c["Is_Freeway"] == 1,
        ),
        (
            "Áp lực Giờ cao điểm (07h–09h & 16h–18h ngày thường)",
            "Thời điểm giao thông",
            df_c["Is_Rush_Hour"] == 1,
        ),
        (
            "Điều kiện Ban đêm / Thiếu ánh sáng tự nhiên (Night)",
            "Ánh sáng & Tầm nhìn",
            df_c["Is_Night"] == 1,
        ),
        (
            "Va chạm gây Phong tỏa làn đường lưu thông (Lane Blocked)",
            "Hiện trường (NLP Description)",
            desc.str.contains(r"lane blocked|lanes blocked", regex=True),
        ),
        (
            "Xung đột tại Đèn tín hiệu / Giao lộ / Vạch sang đường",
            "Vị trí & Hạ tầng",
            (df_c["Traffic_Signal"] == 1) | (df_c["Junction"] == 1) | (df_c["Crossing"] == 1),
        ),
        (
            "Ùn tắc kéo dài / Va chạm dây chuyền (Queueing / Delay)",
            "Hiện trường (NLP Description)",
            desc.str.contains(r"queueing|expect delays|slow traffic|stop-and-go", regex=True),
        ),
        (
            "Độ ẩm không khí cao (> 70% — dễ trơn trượt / sương mù)",
            "Thời tiết & Khí tượng",
            df_c["Humidity_pct"] > 70,
        ),
        (
            "Sự cố Lề đường / Dải phân cách / Xe hỏng (Shoulder / Median)",
            "Hiện trường (NLP Description)",
            desc.str.contains(r"shoulder|median|disabled|recovery work|overturned", regex=True),
        ),
        (
            "Thời tiết bất lợi trực tiếp (Mưa, Sương mù, Tuyết, Giông gió)",
            "Thời tiết & Khí tượng",
            df_c["Is_Adverse_Weather"] == 1,
        ),
        (
            "Tầm nhìn xa suy giảm (< 5 dặm)",
            "Ánh sáng & Tầm nhìn",
            df_c["Is_Low_Vis"] == 1,
        ),
    ]

    contributing_factors = []
    for label, category, mask in factor_definitions:
        sub = df_c[mask]
        cnt = int(len(sub))
        contributing_factors.append({
            "factor": label,
            "category": category,
            "count": cnt,
            "pct_of_total": round(cnt / total * 100, 2),
            "severe_pct": round(float((sub["Severity"] >= 3).mean() * 100), 1) if cnt else 0.0,
            "avg_duration_min": round(float(sub["Duration_Minutes"].mean()), 1) if cnt else 0.0,
        })

    contributing_factors.sort(key=lambda x: x["count"], reverse=True)

    return {
        "cause_clusters": raw_profiles,
        "contributing_factors": contributing_factors,
    }


def main():
    t0 = time.perf_counter()
    print("[ML-Insights] Loading cleaned dataset...")
    df = pd.read_csv(CLEAN_CSV)

    print("[ML-Insights] 1/2 Running K-Means Spatial Hotspot Clustering...")
    spatial = run_spatial_hotspot_clustering(df)

    print("[ML-Insights] 2/2 Running K-Means Cause Profiling & NLP Factor Mining...")
    causes = run_cause_and_factor_mining(df)

    output = {
        "total_records": int(len(df)),
        "compute_seconds": round(time.perf_counter() - t0, 2),
        "spatial_hotspots": spatial,
        "cause_analysis": causes,
    }
    OUT_JSON.write_text(json.dumps(output, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[ML-Insights] Done in {output['compute_seconds']}s -> {OUT_JSON}")
    print("\nTop Spatial Clusters:")
    for c in spatial["clusters"]:
        print(f"  #{c['rank']} {c['region_name']}: {c['accident_count']:,} ({c['share_pct']}%) | Severe: {c['severe_pct']}%")
    print("\nK-Means Cause Clusters:")
    for p in causes["cause_clusters"]:
        print(f"  #{p['rank']} {p['cause_group']}: {p['count']:,} ({p['share_pct']}%) | Severe: {p['severe_pct']}%")


if __name__ == "__main__":
    main()
