# Đặc tả API Hệ thống Phân tích Kinh doanh Bán lẻ (OLAP Read-Only)

Tài liệu này mô tả chi tiết các endpoint REST API chỉ đọc của hệ thống (phục vụ tích hợp Frontend React/ECharts và viết **Chương 3 – Phân tích và thiết kế hệ thống**).

## 1. Quy ước chung
- **Base URL (môi trường phát triển):** `http://127.0.0.1:8000`
- **Swagger UI:** `http://127.0.0.1:8000/docs`
- **Tham số lọc dùng chung (tùy chọn):**
  - `date_from` (`YYYY-MM-DD`): ngày bắt đầu
  - `date_to` (`YYYY-MM-DD`): ngày kết thúc (`date_from <= date_to`)
  - `country` (`string`): tên quốc gia (lấy từ `/filters/options`)
  - `category` (`string`): nhóm ngành hàng thật (lấy từ `/filters/options`)
- **Cấu trúc phản hồi lỗi chuẩn (`400`, `404`, `422`):**
```json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "query.date_from: Input should be a valid date or datetime..."
  }
}
```

---

## 2. Danh sách các API

| Endpoint | Method | Mô tả | Input chính | Mã lỗi |
| :--- | :--- | :--- | :--- | :--- |
| `/health` | `GET` | Kiểm tra kết nối DuckDB | Không | `404` (thiếu DB) |
| `/filters/options` | `GET` | Lấy danh sách quốc gia, nhóm hàng, khoảng ngày | Không | `404` |
| `/kpi` | `GET` | Chỉ số KPI tổng quan, lợi nhuận gộp giả định, tỷ lệ hoàn theo giá trị | `date_from`, `date_to`, `country`, `category` | `422` |
| `/revenue/trend` | `GET` | Chuỗi xu hướng doanh thu theo ngày/tuần/tháng | `granularity` (`day\|week\|month`) + bộ lọc chung | `422` |
| `/abc` | `GET` | Phân loại SKU nhóm A/B/C (loại mã phi sản phẩm) + đối soát tổng | Bộ lọc chung | `422` |
| `/rfm` | `GET` | Phân khúc khách hàng RFM theo ngưỡng tham số hóa | Bộ lọc chung + `vip_r_min`, `vip_f_min`, `vip_m_min`, `at_risk_r_max` (`1..5`) | `422` |

---

## 3. Chi tiết Input / Output ví dụ (từ dữ liệu chạy thực)

### 3.1. `GET /health`
```json
{
  "status": "ok",
  "database": "duckdb (read-only)",
  "fact_sales_rows": 534129
}
```

### 3.2. `GET /kpi`
**Ví dụ output (không lọc):**
```json
{
  "net_revenue": 9748131.07,
  "gross_revenue": 10642110.8,
  "returns_value": -893979.73,
  "valid_orders": 19960,
  "aov_gross": 533.17,
  "simulated_gross_profit": 3931126.06,
  "gross_profit_note": "Lợi nhuận gộp giả định mô phỏng theo cost_ratio từng nhóm hàng (không tính mã phi sản phẩm).",
  "return_rate_by_value_pct": 8.4,
  "return_rate_note": "Tỷ lệ hoàn tính theo giá trị (|Giá trị hoàn trả| / Doanh thu gộp * 100%).",
  "physical_products_return_rate_by_value_pct": 4.64
}
```

### 3.3. `GET /revenue/trend?granularity=month`
**Ví dụ output (rút gọn):**
```json
{
  "granularity": "month",
  "points": [
    {
      "period": "2010-12",
      "gross_revenue": 821452.73,
      "returns_value": -74729.12,
      "net_revenue": 746723.61,
      "valid_orders": 1559
    }
  ]
}
```

### 3.4. `GET /abc`
**Ví dụ output (không lọc):**
```json
{
  "total_positive_skus": 3898,
  "total_positive_revenue": 9771632.7,
  "classes": [
    { "abc_class": "A", "sku_count": 840, "sku_pct": 21.55, "total_revenue": 7817454.1, "revenue_pct": 80.0 },
    { "abc_class": "B", "sku_count": 979, "sku_pct": 25.12, "total_revenue": 1466268.43, "revenue_pct": 15.01 },
    { "abc_class": "C", "sku_count": 2079, "sku_pct": 53.34, "total_revenue": 487910.17, "revenue_pct": 4.99 }
  ],
  "reconciliation": {
    "abc_basis": "Doanh thu thuần (bán trừ hoàn trả) của các sản phẩm thật có net_revenue > 0",
    "abc_base_net_revenue": 9771632.7,
    "non_product_fees_net_revenue": -23187.09,
    "excluded_non_positive_sku_net_revenue": -314.54,
    "sum_of_parts": 9748131.07,
    "system_total_net_revenue": 9748131.07,
    "reconciled_100pct": true
  }
}
```

### 3.5. `GET /rfm`
**Ví dụ output (không lọc, ngưỡng mặc định):**
```json
{
  "total_identified_customers": 4319,
  "raw_identified_ids_in_dim": 4371,
  "frequency_tie_handling": "Xử lý hòa điểm Frequency bằng ngưỡng cố định (1->1, 2->2, 3-4->3, 5-9->4, >=10->5) để khách cùng số đơn luôn nhận cùng điểm F.",
  "customer_count_explanation": "dim_customer có 4.371 mã khách định danh (+1 UNKNOWN = 4.372), nhưng chỉ ~4.319-4.338 khách được chấm điểm RFM vì các mã chỉ phát sinh đơn hủy/hoàn trả hoặc có tổng chi tiêu thuần <= 0 bị loại khỏi RFM.",
  "thresholds": { "vip_r_min": 4, "vip_f_min": 4, "vip_m_min": 4, "at_risk_r_max": 2 },
  "segments": [
    { "segment": "VIP / Champions", "customer_count": 789, "avg_recency_days": 11.5, "avg_frequency": 12.7, "total_monetary": 5282465.91 }
  ]
}
```
