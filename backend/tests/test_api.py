"""Kiểm thử tự động (pytest) cho toàn bộ API chỉ đọc và đối chiếu SQL độc lập."""

from __future__ import annotations

import sys
from pathlib import Path

import duckdb
from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.api.main import app  # noqa: E402

client = TestClient(app)
DB_PATH = PROJECT_ROOT / "data" / "processed" / "retail_clean.duckdb"


def test_health() -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["fact_sales_rows"] == 534129


def test_filter_options() -> None:
    resp = client.get("/filters/options")
    assert resp.status_code == 200
    data = resp.json()
    assert "United Kingdom" in data["countries"]
    assert "Non-Product" not in data["categories"]
    assert data["min_date"] <= data["max_date"]


def test_kpi_normal_empty_invalid_and_sql_crosscheck() -> None:
    # 1. Trường hợp không lọc: đối chiếu độc lập với SQL gốc
    resp = client.get("/kpi")
    assert resp.status_code == 200
    data = resp.json()
    assert data["net_revenue"] == 9748131.07
    assert data["return_rate_by_value_pct"] == 8.4
    assert data["physical_products_return_rate_by_value_pct"] == 4.64

    con = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        sql_net = con.execute("SELECT ROUND(SUM(line_amount), 2) FROM fact_sales").fetchone()[0]
        assert data["net_revenue"] == float(sql_net)
    finally:
        con.close()

    # 2. Bộ lọc rỗng (không có dữ liệu)
    resp_empty = client.get("/kpi", params={"date_from": "2099-01-01", "date_to": "2099-01-31"})
    assert resp_empty.status_code == 200
    assert resp_empty.json()["net_revenue"] == 0.0
    assert resp_empty.json()["valid_orders"] == 0

    # 3. Tham số sai -> 422 chuẩn {error: {code, message}}
    resp_bad_date = client.get("/kpi", params={"date_from": "not-a-date"})
    assert resp_bad_date.status_code == 422
    assert "error" in resp_bad_date.json()
    assert resp_bad_date.json()["error"]["code"] == "VALIDATION_ERROR"

    resp_bad_range = client.get("/kpi", params={"date_from": "2011-12-01", "date_to": "2011-01-01"})
    assert resp_bad_range.status_code == 422
    assert resp_bad_range.json()["error"]["code"] == "INVALID_DATE_RANGE"


def test_revenue_trend_granularities_and_validation() -> None:
    for gran in ("day", "week", "month"):
        resp = client.get("/revenue/trend", params={"granularity": gran})
        assert resp.status_code == 200
        body = resp.json()
        assert body["granularity"] == gran
        total_net = round(sum(p["net_revenue"] for p in body["points"]), 2)
        assert abs(total_net - 9748131.07) < 0.05

    # Bộ lọc rỗng
    resp_empty = client.get("/revenue/trend", params={"country": "NonExistentCountry"})
    assert resp_empty.status_code == 200
    assert resp_empty.json()["points"] == []

    # Granularity sai -> 422
    resp_bad = client.get("/revenue/trend", params={"granularity": "year"})
    assert resp_bad.status_code == 422
    assert "error" in resp_bad.json()


def test_abc_reconciliation_filtered_empty_and_invalid() -> None:
    # Không lọc
    resp = client.get("/abc")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total_positive_skus"] == 3898
    assert body["reconciliation"]["reconciled_100pct"] is True
    assert body["reconciliation"]["system_total_net_revenue"] == 9748131.07

    # Có bộ lọc quốc gia
    resp_uk = client.get("/abc", params={"country": "United Kingdom"})
    assert resp_uk.status_code == 200
    assert resp_uk.json()["reconciliation"]["reconciled_100pct"] is True

    # Bộ lọc rỗng
    resp_empty = client.get("/abc", params={"date_from": "2099-01-01"})
    assert resp_empty.status_code == 200
    assert resp_empty.json()["total_positive_skus"] == 0
    assert resp_empty.json()["classes"] == []

    # Tham số sai
    resp_bad = client.get("/abc", params={"date_to": "2011-99-99"})
    assert resp_bad.status_code == 422
    assert "error" in resp_bad.json()


def test_rfm_normal_thresholds_empty_and_invalid() -> None:
    resp = client.get("/rfm")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total_identified_customers"] > 4300
    assert body["raw_identified_ids_in_dim"] == 4371
    assert "Frequency" in body["frequency_tie_handling"]
    assert len(body["segments"]) == 6

    # Thay đổi ngưỡng tham số
    resp_strict = client.get("/rfm", params={"vip_r_min": 5, "vip_f_min": 5, "vip_m_min": 5})
    assert resp_strict.status_code == 200
    vip_default = next(s["customer_count"] for s in body["segments"] if s["segment"] == "VIP / Champions")
    vip_strict = next(s["customer_count"] for s in resp_strict.json()["segments"] if s["segment"] == "VIP / Champions")
    assert vip_strict <= vip_default

    # Bộ lọc rỗng
    resp_empty = client.get("/rfm", params={"date_from": "2099-01-01"})
    assert resp_empty.status_code == 200
    assert resp_empty.json()["total_identified_customers"] == 0

    # Ngưỡng ngoài [1, 5] -> 422
    resp_bad = client.get("/rfm", params={"vip_r_min": 9})
    assert resp_bad.status_code == 422
    assert "error" in resp_bad.json()
