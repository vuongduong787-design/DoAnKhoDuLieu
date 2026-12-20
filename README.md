# Đồ Án Cuối Kỳ Môn Kho Dữ Liệu — Phân Tích Các Yếu Tố Liên Quan & Dự Báo Mức Độ Nghiêm Trọng Tai Nạn Giao Thông

## 1. Tổng quan kiến trúc nâng cấp (Galaxy Schema + Snowflake Dimensions)

Đồ án được thiết kế theo mô hình **Fact Constellation (Galaxy Schema)** kết hợp **Snowflake Dimensions** trên hệ quản trị cơ sở dữ liệu **MySQL / MariaDB (XAMPP)** (`DW_TrafficAccident`) gồm **18 bảng**:

### A. Vùng trung gian (Staging Layer — 1 bảng)
- `StgAccident` (**99.999 dòng × 55 cột**): Lưu dữ liệu sau bước làm sạch và trích xuất đặc trưng bằng Python/Pandas từ file nguồn `AccidentCleanedExel.xlsx` (99.999 dòng × 46 cột).

### B. Hai nhánh phân cấp Snowflake (6 bảng Dimension)
1. **Nhánh Snowflake Địa lý (4 tầng):**
   `DimLocation` (19.199 dòng) → `DimCity` (836 dòng) → `DimCounty` (71 dòng) → `DimState` (3 bang: CA, OH, WV).
2. **Nhánh Snowflake Thời tiết (2 tầng):**
   `DimWeather` (836 tổ hợp chi tiết) → `DimWeatherGroup` (7 nhóm rủi ro khí tượng).

### C. Các bảng chiều dùng chung — Conformed Dimensions (6 bảng)
- `DimDate` (340 ngày, phân cấp Năm → Quý → Tháng → Thứ)
- `DimTime` (1.440 mốc giờ-phút, phân cấp Khung buổi & Khung giờ cao điểm)
- `DimRoadFeature` (107 tổ hợp hạ tầng đường bộ: Nút giao, Đèn tín hiệu, Vạch sang đường, Biển dừng, Đường sắt...)
- `DimEnvironment` (20 tổ hợp điều kiện Ngày/Đêm, Chạng vạng & Tầm nhìn xa)
- `DimSeverity` (4 mức độ nghiêm trọng 1 → 4)
- `DimSource` (2 nguồn thu thập cảm biến/API giao thông)

### D. Chòm sao sự kiện — Fact Constellation / Galaxy Schema (5 bảng Fact)
1. `FactAccident` (**99.999 dòng** — Grain giao dịch: 1 dòng = 1 sự kiện tai nạn)
2. `FactWeatherImpact` (**49.362 dòng** — Grain: Ngày × Thành phố × Nhóm thời tiết)
3. `FactRoadSafety` (**4.151 dòng** — Grain: Quận/Hạt × Đặc điểm hạ tầng × Môi trường ánh sáng × Mức độ)
4. `FactTrafficTime` (**42.588 dòng** — Grain: Ngày × Khung giờ tròn `HH00` × Quận/Hạt)
5. `FactSeveritySummary` (**11.582 dòng** — Grain: Ngày × Bang × Nhóm thời tiết × Hạ tầng × Mức độ)

> **Đối soát toàn vẹn ETL:** Tổng số vụ trên cả 5 bảng Fact đều khớp tuyệt đối **99.999 = 99.999** với `StgAccident`.

---

## 2. Kết quả Phân tích Machine Learning (Điểm nóng, Nguyên nhân & Dự báo `Severity`)

1. **Phân tích "Tai nạn chủ yếu ở đâu?" (`scripts/04_ml_hotspot_and_causes.py`):**
   - **Phân cụm không gian K-Means (`k = 7`, Silhouette Score = `0,5035`)** trên 99.999 tọa độ GPS `(Start_Lat, Start_Lng)`:
     - Cụm #1: **Los Angeles – Long Beach (CA)** (`31.858` vụ · **31,86%**)
     - Cụm #2: **Riverside – Corona (CA)** (`17.122` vụ · **17,12%**)
     - Cụm #3: **Oakland – San Francisco (CA)** (`15.834` vụ · **15,83%**)
     - Cụm #4: **San Jose – Fremont (CA)** (`13.697` vụ · **13,70%**)
     - Cụm #5: **Sacramento – Stockton (CA)** (`12.602` vụ · **12,60%**)
     - Cụm #6: **San Diego – El Cajon (CA)** (`8.158` vụ · **8,16%**)
     - Cụm #7: **Dayton – Columbus (OH)** (`728` vụ · **0,73%**)
   - **Theo vị trí đường bộ:** **61,42%** xảy ra tại khu vực **Lối ra / Nhập làn (`Exit / Ramp`)** và **42,63%** nằm trên trục **Cao tốc Liên bang (`I-10`, `I-5`, `I-80`, `US-101`...)**.

2. **Phân tích "Nguyên nhân / Yếu tố chủ yếu là gì?" (K-Means Cause Profiling + NLP `Description`):**
   - **Nhóm 1 (44,08% · 44.084 vụ):** Áp lực mật độ lưu thông Ban ngày & Giờ cao điểm trên Trục chính / Cao tốc.
   - **Nhóm 2 (26,54% · 26.538 vụ):** Lưu thông Ban đêm & Rạng sáng (hạn chế tầm quan sát ánh sáng, tỷ lệ nghiêm trọng 50,0%).
   - **Nhóm 3 (14,79% · 14.789 vụ):** Xung đột giao cắt tại Đèn tín hiệu & Ngã tư nội đô.
   - **Nhóm 4 (9,97% · 9.971 vụ):** Xung đột chuyển làn vận tốc cao tại Nút giao lập thể (`Junction` — tỷ lệ nghiêm trọng cao nhất **58,7%**).
   - **Nhóm 5 (4,62% · 4.617 vụ):** Thời tiết xấu trực tiếp & Suy giảm tầm nhìn (Mưa trơn trượt, Sương mù < 5 dặm).

3. **Dự báo Mức độ Nghiêm trọng (`Severity` — `scripts/03_train_ml_models.py`):**
- **Tập dữ liệu:** 79.999 mẫu huấn luyện (80%) / 20.000 mẫu kiểm thử độc lập (20%, Stratified Split).
- **Chống Data Leakage:** Chủ động loại bỏ `Duration_Minutes` và `End_Time` khỏi biến đầu vào vì đây là thông tin chỉ biết sau khi sự cố kết thúc.
- **Kết quả so sánh 4 mô hình:**
  | Mô hình | Accuracy | Weighted F1 | Precision | Recall |
  |---|---|---|---|---|
  | **Random Forest (Best)** | **81,19%** | **81,12%** | **81,11%** | **81,19%** |
  | Gradient Boosting (HistGBM) | 80,92% | 80,97% | 80,94% | 80,92% |
  | Decision Tree | 80,59% | 80,53% | 80,50% | 80,59% |
  | Logistic Regression | 80,55% | 80,45% | 80,38% | 80,55% |

---

## 3. Cấu trúc thư mục đồ án

```text
DoAnKhoDuLieu/
├── data/
│   ├── raw/
│   │   ├── AccidentCleanedExel.xlsx       # Dữ liệu gốc (99.999 dòng x 46 cột)
│   │   └── profile_summary.json           # Thống kê khảo sát dữ liệu gốc
│   └── processed/
│       ├── Accident_Cleaned.csv           # Dữ liệu sạch sau ETL (99.999 x 55 cột)
│       ├── Accident_Missing_Report.csv    # Báo cáo xử lý dữ liệu thiếu trước/sau ETL
│       ├── etl_quality_summary.json       # Tổng hợp chất lượng ETL
│       └── dw_audit_report.json           # Kết quả kiểm định & đối soát 18 bảng MySQL
├── sql/
│   ├── 01_schema_galaxy_snowflake.sql     # DDL tạo 18 bảng & khóa ngoại Galaxy-Snowflake
│   ├── 02_etl_load_warehouse.sql          # SQL ETL nạp 12 bảng Dim & 5 bảng Fact
│   └── 03_olap_queries.sql                # 9 truy vấn OLAP (ROLLUP, Drill-Down, Window, Drill-Across)
├── scripts/
│   ├── 00_profile_raw_data.py             # Khảo sát dữ liệu thô
│   ├── 01_etl_clean.py                    # Pipeline Python làm sạch & trích xuất đặc trưng
│   ├── 02_load_mysql_dw.py                # Tự động dựng & nạp toàn bộ Kho dữ liệu MySQL
│   └── 03_train_ml_models.py              # Huấn luyện & đánh giá 4 mô hình ML dự đoán Severity
├── models/
│   ├── best_severity_model.joblib         # Mô hình Random Forest tốt nhất đã đóng gói Pipeline
│   └── ml_metrics.json                    # Chỉ số đánh giá, Confusion Matrix & Feature Importance
├── app/
│   ├── app.py                             # Backend Flask kết nối trực tiếp MySQL + API dự báo ML
│   └── templates/index.html               # Giao diện Web Dashboard 5 phân hệ tương tác
└── run_dashboard.bat                      # File chạy nhanh 1-click mở MySQL & Web Dashboard
```

---

## 4. Hướng dẫn chạy Demo khi báo cáo với Giảng viên

### Cách 1: Chạy nhanh bằng 1 cú nhấp chuột
Nhấp đúp vào file **`run_dashboard.bat`**. Chương trình sẽ tự động kiểm tra/bật MySQL của XAMPP và mở trình duyệt tại địa chỉ:
`http://127.0.0.1:5000`

### Cách 2: Mở sơ đồ quan hệ 18 bảng trong phpMyAdmin
1. Bật **Apache** và **MySQL** trong XAMPP Control Panel → mở `http://localhost/phpmyadmin`.
2. Chọn cơ sở dữ liệu **`DW_TrafficAccident`** → chuyển sang tab **More → Designer** để trình chiếu trực quan sơ đồ liên kết khóa ngoại giữa 5 bảng Fact và 12 bảng Dimension (Snowflake).

### Cách 3: Chạy lại từng bước Pipeline bằng dòng lệnh (nếu giảng viên yêu cầu demo ETL từ đầu)
```bat
.venv\Scripts\python.exe scripts\01_etl_clean.py
.venv\Scripts\python.exe scripts\02_load_mysql_dw.py
.venv\Scripts\python.exe scripts\03_train_ml_models.py
.venv\Scripts\python.exe app\app.py
```
