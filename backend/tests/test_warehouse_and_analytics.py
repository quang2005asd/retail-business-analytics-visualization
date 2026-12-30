"""Verification tests for ETL waterfall, DuckDB Star Schema, ABC/Pareto, and RFM."""

import json
from pathlib import Path

import duckdb

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DB_PATH = PROJECT_ROOT / "data" / "processed" / "retail_clean.duckdb"
AUDIT_REPORT_PATH = PROJECT_ROOT / "reports" / "etl_audit_report.json"


def test_etl_waterfall_and_split_c() -> None:
    report = json.loads(AUDIT_REPORT_PATH.read_text(encoding="utf-8"))
    assert report["total_raw_rows"] == 541909
    assert report["waterfall_reconciled_100pct"] is True
    assert report["waterfall_accounted_total"] == report["total_raw_rows"]

    # Both 'C' cancellations and non-'C' negative qty rows are tracked separately
    assert report["cancel_invoice_c_rows"] > 0
    assert report["neg_qty_non_cancel_rows"] > 0
    assert report["return_rate_c_pct"] > 0

    # Net revenue remains unchanged and reconciled
    assert report["net_revenue"] == 9748131.07
    assert report["duckdb_verification"]["matches_polars_100pct"] is True


def test_star_schema_integrity_and_reconciliation() -> None:
    con = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        # Check no orphan foreign keys
        orphan_dates = con.execute(
            "SELECT COUNT(*) FROM fact_sales f LEFT JOIN dim_date d ON f.date_key = d.date_key WHERE d.date_key IS NULL"
        ).fetchone()[0]
        orphan_products = con.execute(
            "SELECT COUNT(*) FROM fact_sales f LEFT JOIN dim_product p ON f.product_key = p.product_key WHERE p.product_key IS NULL"
        ).fetchone()[0]
        orphan_customers = con.execute(
            "SELECT COUNT(*) FROM fact_sales f LEFT JOIN dim_customer c ON f.customer_key = c.customer_key WHERE c.customer_key IS NULL"
        ).fetchone()[0]
        orphan_regions = con.execute(
            "SELECT COUNT(*) FROM fact_sales f LEFT JOIN dim_region r ON f.region_key = r.region_key WHERE r.region_key IS NULL"
        ).fetchone()[0]

        assert orphan_dates == 0
        assert orphan_products == 0
        assert orphan_customers == 0
        assert orphan_regions == 0

        # Check 100% net revenue reconciliation
        fact_net = con.execute("SELECT ROUND(SUM(line_amount), 2) FROM fact_sales").fetchone()[0]
        agg_net = con.execute("SELECT ROUND(SUM(net_revenue), 2) FROM agg_sales_daily").fetchone()[0]
        assert fact_net == 9748131.07
        assert abs(fact_net - agg_net) < 0.01
    finally:
        con.close()


def test_abc_pareto_invariants() -> None:
    con = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        classes = {
            row[0]
            for row in con.execute("SELECT DISTINCT abc_class FROM analytics_abc_products").fetchall()
        }
        assert classes == {"A", "B", "C"}

        min_neg = con.execute(
            "SELECT COUNT(*) FROM analytics_abc_products WHERE net_revenue <= 0"
        ).fetchone()[0]
        assert min_neg == 0

        # Ensure no non-product fee/adjustment codes leak into ABC ranking
        fee_leaks = con.execute(
            """
            SELECT COUNT(*)
            FROM analytics_abc_products a
            JOIN dim_product p ON a.product_key = p.product_key
            WHERE p.is_non_product = TRUE
               OR UPPER(a.stock_code) IN ('POST', 'DOT', 'M', 'B', 'CRUK', 'BANK CHARGES', 'C2', 'D', 'S', 'AMAZONFEE')
            """
        ).fetchone()[0]
        assert fee_leaks == 0

        class_a_pct = con.execute(
            """
            SELECT ROUND(
                SUM(CASE WHEN abc_class = 'A' THEN net_revenue ELSE 0 END) * 100.0
                / SUM(net_revenue),
                2
            )
            FROM analytics_abc_products
            """
        ).fetchone()[0]
        assert 79.0 <= class_a_pct <= 81.0
    finally:
        con.close()


def test_rfm_invariants() -> None:
    con = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        unknown_cnt = con.execute(
            "SELECT COUNT(*) FROM analytics_rfm_customers WHERE customer_id = 'UNKNOWN'"
        ).fetchone()[0]
        assert unknown_cnt == 0

        invalid_scores = con.execute(
            """
            SELECT COUNT(*) FROM analytics_rfm_customers
            WHERE r_score NOT BETWEEN 1 AND 5
               OR f_score NOT BETWEEN 1 AND 5
               OR m_score NOT BETWEEN 1 AND 5
            """
        ).fetchone()[0]
        assert invalid_scores == 0
    finally:
        con.close()
