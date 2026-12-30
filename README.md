# Retail Business Analytics & Interactive Data Visualization System

**Đề tài:** Xây dựng hệ thống hỗ trợ phân tích kinh doanh bán lẻ thông qua trực quan hóa dữ liệu  
**Sinh viên thực hiện:** Nguyễn Việt Quang (MSSV: 1771020578 – Lớp: CNTT 17-13)  
**Giảng viên hướng dẫn:** ThS. Lê Thái Bảo  
**Khoa Công nghệ thông tin – Trường Đại học Đại Nam (K17, 2026–2027)**

---

## Kiến trúc & Công nghệ chốt
- **Backend:** Python 3.12+, FastAPI, Polars
- **Kho dữ liệu OLAP:** **DuckDB** (Star Schema: `fact_sales`, `dim_date`, `dim_product`, `dim_customer`, `dim_region`, `agg_sales_daily`)
- **Frontend:** ReactJS + TypeScript + Apache ECharts
- **Dữ liệu chuẩn Lõi MVP:** [UCI Online Retail (Dataset ID #352)](https://archive.ics.uci.edu/dataset/352/online-retail) – 541.909 bản ghi

> **Lưu ý về giả định mô phỏng:** Bộ dữ liệu UCI Online Retail (#352) không có sẵn giá vốn hàng bán và phân loại ngành hàng. Hệ thống sử dụng bộ từ khóa mô tả và tỷ lệ giá vốn giả định (`cost_ratio` trong khoảng `0.50 - 0.70`) tại `backend/etl/category_rules.py` chỉ để phục vụ minh họa và kiểm thử hệ thống, **không dùng để kết luận lợi nhuận thực tế của doanh nghiệp**.

## Cấu trúc thư mục
```text
retail-business-analytics-visualization/
├── backend/
│   ├── etl/          # Kiểm toán dữ liệu bẩn & quy tắc nhóm hàng/giá vốn giả định
│   ├── warehouse/    # Lược đồ Star Schema trên DuckDB
│   ├── analytics/    # Mô hình RFM, Pareto ABC
│   ├── api/          # FastAPI OLAP chỉ đọc (routers, schemas, db)
│   └── tests/        # Kiểm thử tự động pytest (ETL, Star Schema, ABC, RFM, API)
├── scripts/          # Script đo hiệu năng benchmark_api.py (N=100)
├── docs/             # Đặc tả API (api_spec.md)
├── reports/          # Biên bản kiểm toán ETL, kết quả ABC/RFM & benchmark
└── data/             # Dữ liệu thô và DuckDB local (không đẩy lên Git)
```

## Hướng dẫn cài đặt và chạy hệ thống

### 1. Chạy lại Pipeline ETL & Star Schema (từ dữ liệu gốc)
```powershell
.\.venv\Scripts\python.exe backend\etl\audit_and_rfm.py
.\.venv\Scripts\python.exe backend\warehouse\star_schema.py
.\.venv\Scripts\python.exe backend\analytics\abc_pareto.py
.\.venv\Scripts\python.exe backend\analytics\rfm.py
```

### 2. Khởi chạy FastAPI Backend (`uvicorn`)
```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.api.main:app --reload --port 8000
```
- Mở Swagger UI để gọi thử API: `http://127.0.0.1:8000/docs`
- Xem đặc tả chi tiết tại [docs/api_spec.md](docs/api_spec.md).

### 3. Chạy kiểm thử tự động (`pytest`) & Đo hiệu năng (`N = 100`)
```powershell
.\.venv\Scripts\python.exe -m pytest -v
.\.venv\Scripts\python.exe scripts\benchmark_api.py
```
