"""ABC / Pareto Product Revenue Classification on DuckDB Star Schema.

Classifies all SKUs with positive net revenue into:
- Class A: Top SKUs contributing up to 80% of cumulative net revenue
- Class B: Next SKUs contributing 80% -> 95% (15%) of net revenue
- Class C: Remaining SKUs contributing 95% -> 100% (5%) of net revenue
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import duckdb
import polars as pl

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DB_PATH = PROJECT_ROOT / "data" / "processed" / "retail_clean.duckdb"
REPORTS_DIR = PROJECT_ROOT / "reports"


def run_abc_analysis(db_path: Path = DB_PATH) -> dict:
    """Compute ABC/Pareto classification from fact_sales and dim_product."""
    if not db_path.exists():
        raise FileNotFoundError(f"DuckDB not found at {db_path}")

    t0 = time.perf_counter()
    con = duckdb.connect(str(db_path))

    con.execute("DROP TABLE IF EXISTS analytics_abc_products")
    con.execute(
        """
        CREATE TABLE analytics_abc_products AS
        WITH sku_agg AS (
            SELECT
                p.product_key,
                p.stock_code,
                p.description,
                p.category,
                COUNT(DISTINCT CASE WHEN NOT f.is_return THEN f.invoice_no END) AS order_count,
                SUM(f.quantity) AS net_units,
                ROUND(SUM(f.line_amount), 2) AS net_revenue
            FROM fact_sales f
            JOIN dim_product p ON f.product_key = p.product_key
            WHERE NOT p.is_non_product
            GROUP BY p.product_key, p.stock_code, p.description, p.category
            HAVING SUM(f.line_amount) > 0
        ),
        ranked AS (
            SELECT
                *,
                SUM(net_revenue) OVER () AS total_positive_revenue,
                SUM(net_revenue) OVER (
                    ORDER BY net_revenue DESC, stock_code ASC
                    ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
                ) AS cumulative_revenue
            FROM sku_agg
        ),
        with_pct AS (
            SELECT
                product_key,
                stock_code,
                description,
                category,
                order_count,
                net_units,
                net_revenue,
                ROUND(net_revenue * 100.0 / total_positive_revenue, 4) AS revenue_share_pct,
                ROUND(cumulative_revenue, 2) AS cumulative_revenue,
                ROUND(cumulative_revenue * 100.0 / total_positive_revenue, 4) AS cumulative_share_pct
            FROM ranked
        ),
        with_prev AS (
            SELECT
                *,
                COALESCE(
                    LAG(cumulative_share_pct) OVER (ORDER BY net_revenue DESC, stock_code ASC),
                    0.0
                ) AS prev_cumulative_pct
            FROM with_pct
        )
        SELECT
            ROW_NUMBER() OVER (ORDER BY net_revenue DESC, stock_code ASC)::INTEGER AS rank,
            product_key,
            stock_code,
            description,
            category,
            order_count,
            net_units,
            net_revenue,
            revenue_share_pct,
            cumulative_revenue,
            cumulative_share_pct,
            CASE
                WHEN prev_cumulative_pct < 80.0 THEN 'A'
                WHEN prev_cumulative_pct < 95.0 THEN 'B'
                ELSE 'C'
            END AS abc_class
        FROM with_prev
        ORDER BY rank
        """
    )

    abc_summary = pl.from_arrow(
        con.sql(
            """
            SELECT
                abc_class,
                COUNT(*) AS sku_count,
                ROUND(COUNT(*) * 100.0 / SUM(COUNT(*)) OVER (), 2) AS sku_pct,
                ROUND(SUM(net_revenue), 2) AS total_revenue,
                ROUND(SUM(net_revenue) * 100.0 / SUM(SUM(net_revenue)) OVER (), 2) AS revenue_pct
            FROM analytics_abc_products
            GROUP BY abc_class
            ORDER BY abc_class
            """
        ).to_arrow_table()
    )

    top_products = pl.from_arrow(
        con.sql(
            """
            SELECT
                rank, stock_code, description, category,
                order_count, net_units, net_revenue,
                revenue_share_pct, cumulative_share_pct, abc_class
            FROM analytics_abc_products
            ORDER BY rank
            LIMIT 50
            """
        ).to_arrow_table()
    )

    con.close()
    elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    abc_summary.write_csv(REPORTS_DIR / "abc_summary.csv")
    top_products.write_csv(REPORTS_DIR / "abc_top_products.csv")

    return {
        "total_positive_skus": int(abc_summary.select(pl.col("sku_count").sum()).item()),
        "total_positive_revenue": round(float(abc_summary.select(pl.col("total_revenue").sum()).item()), 2),
        "classes": abc_summary.to_dicts(),
        "query_time_ms": elapsed_ms,
    }


if __name__ == "__main__":
    res = run_abc_analysis()
    print("=== ABC / PARETO SUMMARY ===")
    print(json.dumps(res, indent=2, ensure_ascii=False))
