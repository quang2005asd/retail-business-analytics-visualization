"""Dimensional Star Schema builder on DuckDB.

Transforms cleaned staging tables (`stg_valid_sales`, `stg_returns`) into a
Kimball-style Star Schema:
- Dimensions: `dim_date`, `dim_product`, `dim_customer`, `dim_region`
- Fact table: `fact_sales` (unified valid sales + returns with `is_return` flag)
- Pre-aggregated OLAP summary: `agg_sales_daily`
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import duckdb

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.etl.category_rules import (  # noqa: E402
    DEFAULT_CATEGORY,
    build_category_sql_case,
    build_cost_ratio_sql_case,
)

DB_PATH = PROJECT_ROOT / "data" / "processed" / "retail_clean.duckdb"
REPORTS_DIR = PROJECT_ROOT / "reports"


def build_star_schema(db_path: Path = DB_PATH) -> dict:
    """Build Star Schema tables in DuckDB and verify revenue reconciliation."""
    if not db_path.exists():
        raise FileNotFoundError(
            f"DuckDB database not found at {db_path}. Run backend/etl/audit_and_rfm.py first."
        )

    t0 = time.perf_counter()
    con = duckdb.connect(str(db_path))

    # Drop existing Star Schema objects cleanly for idempotency
    con.execute("DROP TABLE IF EXISTS agg_sales_daily")
    con.execute("DROP TABLE IF EXISTS fact_sales")
    con.execute("DROP TABLE IF EXISTS dim_date")
    con.execute("DROP TABLE IF EXISTS dim_product")
    con.execute("DROP TABLE IF EXISTS dim_customer")
    con.execute("DROP TABLE IF EXISTS dim_region")

    # 1. Unified staging view (valid sales + returns)
    con.execute(
        """
        CREATE OR REPLACE TEMP VIEW stg_all_transactions AS
        SELECT
            InvoiceNo,
            StockCode,
            COALESCE(NULLIF(TRIM(Description), ''), 'UNKNOWN PRODUCT') AS Description,
            Quantity,
            InvoiceDate,
            UnitPrice,
            COALESCE(NULLIF(TRIM(CustomerID), ''), 'UNKNOWN') AS CustomerID,
            COALESCE(NULLIF(TRIM(Country), ''), 'Unspecified') AS Country,
            is_missing_customer,
            line_amount,
            FALSE AS is_return
        FROM stg_valid_sales
        UNION ALL
        SELECT
            InvoiceNo,
            StockCode,
            COALESCE(NULLIF(TRIM(Description), ''), 'UNKNOWN PRODUCT') AS Description,
            Quantity,
            InvoiceDate,
            UnitPrice,
            COALESCE(NULLIF(TRIM(CustomerID), ''), 'UNKNOWN') AS CustomerID,
            COALESCE(NULLIF(TRIM(Country), ''), 'Unspecified') AS Country,
            is_missing_customer,
            line_amount,
            TRUE AS is_return
        FROM stg_returns
        """
    )

    # 2. dim_date
    con.execute(
        """
        CREATE TABLE dim_date AS
        WITH distinct_dates AS (
            SELECT DISTINCT CAST(InvoiceDate AS DATE) AS full_date
            FROM stg_all_transactions
        )
        SELECT
            CAST(STRFTIME(full_date, '%Y%m%d') AS INTEGER) AS date_key,
            full_date,
            EXTRACT('year' FROM full_date)::INTEGER AS year,
            EXTRACT('quarter' FROM full_date)::INTEGER AS quarter,
            EXTRACT('month' FROM full_date)::INTEGER AS month,
            STRFTIME(full_date, '%Y-%m') AS year_month,
            EXTRACT('day' FROM full_date)::INTEGER AS day,
            EXTRACT('isodow' FROM full_date)::INTEGER AS day_of_week,
            (EXTRACT('isodow' FROM full_date) IN (6, 7)) AS is_weekend
        FROM distinct_dates
        ORDER BY date_key
        """
    )

    # 3. dim_product (phân loại nhóm hàng từ category_rules.py + tỷ lệ giá vốn giả định)
    category_sql = build_category_sql_case("description", "is_non_product")
    cost_ratio_sql = build_cost_ratio_sql_case("category", "is_non_product")

    con.execute(
        f"""
        CREATE TABLE dim_product AS
        WITH ranked_desc AS (
            SELECT
                StockCode,
                Description,
                COUNT(*) AS cnt,
                ROW_NUMBER() OVER (PARTITION BY StockCode ORDER BY COUNT(*) DESC, Description ASC) AS rn
            FROM stg_all_transactions
            GROUP BY StockCode, Description
        ),
        unique_products AS (
            SELECT
                StockCode AS stock_code,
                Description AS description,
                (
                    NOT REGEXP_MATCHES(StockCode, '^[0-9]{{5}}[A-Za-z]*$')
                    AND NOT REGEXP_MATCHES(UPPER(StockCode), '^(DCGS|PADS)')
                ) AS is_non_product
            FROM ranked_desc
            WHERE rn = 1
        ),
        with_category AS (
            SELECT
                ROW_NUMBER() OVER (ORDER BY stock_code)::INTEGER AS product_key,
                stock_code,
                description,
                is_non_product,
                {category_sql} AS category
            FROM unique_products
        )
        SELECT
            product_key,
            stock_code,
            description,
            is_non_product,
            category,
            {cost_ratio_sql} AS cost_ratio
        FROM with_category
        ORDER BY product_key
        """
    )

    # 4. dim_region
    con.execute(
        """
        CREATE TABLE dim_region AS
        WITH distinct_countries AS (
            SELECT DISTINCT Country AS country
            FROM stg_all_transactions
        )
        SELECT
            ROW_NUMBER() OVER (ORDER BY country)::INTEGER AS region_key,
            country,
            CASE
                WHEN country = 'United Kingdom' THEN 'United Kingdom'
                WHEN country IN (
                    'France', 'Germany', 'EIRE', 'Spain', 'Netherlands', 'Belgium',
                    'Switzerland', 'Portugal', 'Norway', 'Italy', 'Channel Islands',
                    'Finland', 'Cyprus', 'Sweden', 'Austria', 'Denmark', 'Poland',
                    'Greece', 'Czech Republic', 'Lithuania', 'Iceland', 'Malta',
                    'European Community'
                ) THEN 'Europe'
                WHEN country IN ('Australia', 'Japan', 'Singapore', 'Hong Kong') THEN 'Asia-Pacific'
                WHEN country IN ('USA', 'Canada', 'Brazil') THEN 'Americas'
                ELSE 'Middle East & Other'
            END AS region_group
        FROM distinct_countries
        ORDER BY region_key
        """
    )

    # 5. dim_customer (customer_key = 0 reserved for UNKNOWN guest transactions)
    con.execute(
        """
        CREATE TABLE dim_customer AS
        WITH cust_country AS (
            SELECT
                CustomerID AS customer_id,
                Country AS primary_country,
                COUNT(*) AS cnt,
                ROW_NUMBER() OVER (PARTITION BY CustomerID ORDER BY COUNT(*) DESC, Country ASC) AS rn
            FROM stg_all_transactions
            WHERE CustomerID <> 'UNKNOWN'
            GROUP BY CustomerID, Country
        ),
        identified AS (
            SELECT
                ROW_NUMBER() OVER (ORDER BY customer_id)::INTEGER AS customer_key,
                customer_id,
                TRUE AS is_identified,
                primary_country
            FROM cust_country
            WHERE rn = 1
        )
        SELECT
            0::INTEGER AS customer_key,
            'UNKNOWN' AS customer_id,
            FALSE AS is_identified,
            'Unspecified' AS primary_country
        UNION ALL
        SELECT * FROM identified
        ORDER BY customer_key
        """
    )

    # 6. fact_sales (giá vốn giả định theo từng nhóm hàng; mã phi sản phẩm không tính lợi nhuận)
    con.execute(
        """
        CREATE TABLE fact_sales AS
        SELECT
            ROW_NUMBER() OVER (ORDER BY s.InvoiceDate, s.InvoiceNo, s.StockCode)::BIGINT AS sales_key,
            s.InvoiceNo AS invoice_no,
            d.date_key,
            p.product_key,
            c.customer_key,
            r.region_key,
            s.is_return,
            s.Quantity::BIGINT AS quantity,
            s.UnitPrice::DOUBLE AS unit_price,
            CASE
                WHEN p.is_non_product THEN 0.0
                ELSE ROUND(s.UnitPrice * p.cost_ratio, 4)
            END AS unit_cost,
            ROUND(s.line_amount, 2) AS line_amount,
            CASE
                WHEN p.is_non_product THEN 0.0
                ELSE ROUND(s.line_amount * p.cost_ratio, 2)
            END AS estimated_cost,
            CASE
                WHEN p.is_non_product THEN 0.0
                ELSE ROUND(s.line_amount * (1.0 - p.cost_ratio), 2)
            END AS gross_profit,
            s.InvoiceDate AS invoice_timestamp
        FROM stg_all_transactions s
        JOIN dim_date d ON CAST(s.InvoiceDate AS DATE) = d.full_date
        JOIN dim_product p ON s.StockCode = p.stock_code
        JOIN dim_customer c ON s.CustomerID = c.customer_id
        JOIN dim_region r ON s.Country = r.country
        """
    )

    # 7. Pre-aggregated OLAP table for sub-second dashboard cross-filtering
    con.execute(
        """
        CREATE TABLE agg_sales_daily AS
        SELECT
            f.date_key,
            d.full_date,
            d.year,
            d.quarter,
            d.month,
            d.year_month,
            f.region_key,
            r.country,
            r.region_group,
            p.category,
            COUNT(DISTINCT CASE WHEN NOT f.is_return THEN f.invoice_no END) AS valid_orders,
            COUNT(DISTINCT CASE WHEN f.is_return THEN f.invoice_no END) AS return_orders,
            SUM(CASE WHEN NOT f.is_return THEN f.line_amount ELSE 0 END) AS gross_revenue,
            SUM(CASE WHEN f.is_return THEN f.line_amount ELSE 0 END) AS returns_value,
            SUM(f.line_amount) AS net_revenue,
            SUM(f.gross_profit) AS gross_profit,
            SUM(f.quantity) AS net_units
        FROM fact_sales f
        JOIN dim_date d ON f.date_key = d.date_key
        JOIN dim_product p ON f.product_key = p.product_key
        JOIN dim_region r ON f.region_key = r.region_key
        GROUP BY
            f.date_key, d.full_date, d.year, d.quarter, d.month, d.year_month,
            f.region_key, r.country, r.region_group, p.category
        """
    )

    # Reconciliation checks + return rate by value (all vs physical products only)
    stg_net = con.execute("SELECT ROUND(SUM(line_amount), 2) FROM stg_all_transactions").fetchone()[0]
    fact_net = con.execute("SELECT ROUND(SUM(line_amount), 2) FROM fact_sales").fetchone()[0]
    agg_net = con.execute("SELECT ROUND(SUM(net_revenue), 2) FROM agg_sales_daily").fetchone()[0]

    return_metrics = con.execute(
        """
        SELECT
            ROUND(SUM(CASE WHEN NOT f.is_return THEN f.line_amount ELSE 0 END), 2) AS all_gross,
            ROUND(SUM(CASE WHEN f.is_return THEN f.line_amount ELSE 0 END), 2) AS all_returns,
            ROUND(SUM(CASE WHEN NOT f.is_return AND NOT p.is_non_product THEN f.line_amount ELSE 0 END), 2) AS prod_gross,
            ROUND(SUM(CASE WHEN f.is_return AND NOT p.is_non_product THEN f.line_amount ELSE 0 END), 2) AS prod_returns
        FROM fact_sales f
        JOIN dim_product p ON f.product_key = p.product_key
        """
    ).fetchone()
    all_gross, all_ret, prod_gross, prod_ret = [float(x) for x in return_metrics]

    cat_coverage = con.execute(
        f"""
        SELECT
            COUNT(DISTINCT CASE WHEN NOT p.is_non_product THEN p.product_key END) AS total_physical_skus,
            COUNT(DISTINCT CASE WHEN NOT p.is_non_product AND p.category <> '{DEFAULT_CATEGORY}' THEN p.product_key END) AS classified_skus,
            ROUND(SUM(CASE WHEN NOT p.is_non_product THEN f.line_amount ELSE 0 END), 2) AS total_physical_rev,
            ROUND(SUM(CASE WHEN NOT p.is_non_product AND p.category <> '{DEFAULT_CATEGORY}' THEN f.line_amount ELSE 0 END), 2) AS classified_rev
        FROM fact_sales f
        JOIN dim_product p ON f.product_key = p.product_key
        """
    ).fetchone()
    tot_phys_skus, cls_skus, tot_phys_rev, cls_rev = [float(x) for x in cat_coverage]

    counts = {
        "dim_date": con.execute("SELECT COUNT(*) FROM dim_date").fetchone()[0],
        "dim_product": con.execute("SELECT COUNT(*) FROM dim_product").fetchone()[0],
        "dim_customer": con.execute("SELECT COUNT(*) FROM dim_customer").fetchone()[0],
        "dim_region": con.execute("SELECT COUNT(*) FROM dim_region").fetchone()[0],
        "fact_sales": con.execute("SELECT COUNT(*) FROM fact_sales").fetchone()[0],
        "agg_sales_daily": con.execute("SELECT COUNT(*) FROM agg_sales_daily").fetchone()[0],
    }

    con.close()
    elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)

    summary = {
        "table_row_counts": counts,
        "staging_net_revenue": float(stg_net),
        "fact_sales_net_revenue": float(fact_net),
        "agg_daily_net_revenue": float(agg_net),
        "reconciled_100pct": (
            abs(float(stg_net) - float(fact_net)) < 0.01
            and abs(float(stg_net) - float(agg_net)) < 0.01
        ),
        "return_rate_by_value": {
            "all_transactions_gross": all_gross,
            "all_transactions_returns": all_ret,
            "all_transactions_return_rate_by_value_pct": round(abs(all_ret) / all_gross * 100, 2),
            "physical_products_gross": prod_gross,
            "physical_products_returns": prod_ret,
            "physical_products_return_rate_by_value_pct": round(abs(prod_ret) / prod_gross * 100, 2),
        },
        "category_coverage": {
            "total_physical_skus": int(tot_phys_skus),
            "classified_physical_skus": int(cls_skus),
            "classified_sku_pct": round(cls_skus / tot_phys_skus * 100, 2) if tot_phys_skus else 0.0,
            "classified_revenue": cls_rev,
            "total_physical_revenue": tot_phys_rev,
            "classified_revenue_pct": round(cls_rev / tot_phys_rev * 100, 2) if tot_phys_rev else 0.0,
        },
        "build_time_ms": elapsed_ms,
    }

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    (REPORTS_DIR / "star_schema_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return summary


if __name__ == "__main__":
    result = build_star_schema()
    print("=== STAR SCHEMA BUILD SUMMARY ===")
    print(json.dumps(result, indent=2, ensure_ascii=False))
