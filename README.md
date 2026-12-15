# Retail Business Analytics & Interactive Data Visualization System

**Đề tài:** Xây dựng hệ thống hỗ trợ phân tích kinh doanh bán lẻ thông qua trực quan hóa dữ liệu  
**Sinh viên thực hiện:** Nguyễn Việt Quang (MSSV: 1771020578 – Lớp: CNTT 17-13)  
**Giảng viên hướng dẫn:** ThS. Lê Thái Bảo  
**Khoa Công nghệ thông tin – Trường Đại học Đại Nam (K17, 2026–2027)**

---

## Kiến trúc & Công nghệ chốt
- **Backend:** Python 3.12+, FastAPI, Polars/Pandas
- **Kho dữ liệu OLAP:** **DuckDB** (Star Schema: `fact_sales`, `dim_date`, `dim_product`, `dim_customer`, `dim_region`)
- **Frontend:** ReactJS + TypeScript + Apache ECharts
- **Dữ liệu chuẩn Lõi MVP:** [UCI Online Retail (Dataset ID #352)](https://archive.ics.uci.edu/dataset/352/online-retail) – 541.909 bản ghi

## Cấu trúc thư mục
```text
retail-business-analytics-visualization/
├── backend/
│   ├── etl/          # Kiểm toán & làm sạch dữ liệu UCI Online Retail (#352)
│   ├── warehouse/    # Lược đồ Star Schema trên DuckDB
│   ├── analytics/    # Mô hình RFM, Pareto ABC & [Mở rộng] FP-Growth
│   └── api/          # FastAPI endpoints cho OLAP lọc chéo & Drill-down
├── frontend/         # React + TypeScript + Apache ECharts
├── benchmarks/       # Script đo hiệu năng p50/p95 trên 541.909+ dòng
├── data/             # Dữ liệu thô và DuckDB local (không đẩy lên Git)
└── reports/          # Biên bản kiểm toán ETL và kết quả đối chiếu
```

## Hướng dẫn chạy thử nghiệm 72h đầu tiên (ETL Audit + RFM)
```powershell
# 1. Kích hoạt môi trường ảo
.\.venv\Scripts\Activate.ps1

# 2. Tải dữ liệu UCI Online Retail (#352) và chạy ETL Audit + RFM Prototype
python backend\etl\audit_and_rfm.py
```
