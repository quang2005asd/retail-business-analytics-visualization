"""RFM Customer Segmentation on DuckDB Star Schema.

Computes Recency, Frequency, and Monetary metrics for identified customers
(`dim_customer.is_identified = TRUE`, excluding guest/unknown transactions).

Note on skewed Frequency distribution:
In retail datasets like UCI Online Retail, a large share of customers purchase
only 1-2 times. Using deterministic tie-breaking (`ORDER BY frequency ASC, monetary ASC`)
inside `NTILE(5)` guarantees reproducible, balanced quintile buckets while
rewarding higher-spending repeat buyers.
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


def run_rfm_segmentation(db_path: Path = DB_PATH) -> dict:
    """Compute RFM scores and business segments from fact_sales and dim_customer."""
    if not db_path.exists():
        raise FileNotFoundError(f"DuckDB not found at {db_path}")

    t0 = time.perf_counter()
    con = duckdb.connect(str(db_path))

    con.execute("DROP TABLE IF EXISTS analytics_rfm_customers")
    con.execute(
        """
        CREATE TABLE analytics_rfm_customers AS
        WITH snapshot AS (
            SELECT MAX(d.full_date) AS max_date
            FROM fact_sales f
            JOIN dim_date d ON f.date_key = d.date_key
            WHERE NOT f.is_return
        ),
        customer_agg AS (
            SELECT
                c.customer_key,
                c.customer_id,
                c.primary_country,
                DATEDIFF('day', MAX(CASE WHEN NOT f.is_return THEN d.full_date END), (SELECT max_date FROM snapshot)) AS recency_days,
                COUNT(DISTINCT CASE WHEN NOT f.is_return THEN f.invoice_no END) AS frequency,
                ROUND(SUM(f.line_amount), 2) AS monetary
            FROM fact_sales f
            JOIN dim_customer c ON f.customer_key = c.customer_key
            JOIN dim_date d ON f.date_key = d.date_key
            WHERE c.is_identified = TRUE
            GROUP BY c.customer_key, c.customer_id, c.primary_country
            HAVING COUNT(DISTINCT CASE WHEN NOT f.is_return THEN f.invoice_no END) > 0
               AND SUM(f.line_amount) > 0
        ),
        scored AS (
            SELECT
                *,
                6 - NTILE(5) OVER (ORDER BY recency_days ASC, monetary DESC) AS r_score,
                NTILE(5) OVER (ORDER BY frequency ASC, monetary ASC) AS f_score,
                NTILE(5) OVER (ORDER BY monetary ASC, frequency ASC) AS m_score
            FROM customer_agg
        )
        SELECT
            customer_key,
            customer_id,
            primary_country,
            recency_days,
            frequency,
            monetary,
            r_score,
            f_score,
            m_score,
            (r_score || f_score || m_score) AS rfm_code,
            CASE
                WHEN r_score >= 4 AND f_score >= 4 AND m_score >= 4 THEN 'VIP / Champions'
                WHEN r_score <= 2 AND f_score >= 4 AND m_score >= 4 THEN 'At-Risk VIP'
                WHEN r_score >= 3 AND f_score >= 3 THEN 'Loyal'
                WHEN r_score >= 4 AND f_score <= 2 THEN 'New / Potential'
                WHEN r_score <= 2 AND f_score <= 2 THEN 'Hibernating'
                ELSE 'Needs Attention'
            END AS segment
        FROM scored
        """
    )

    rfm_summary = pl.from_arrow(
        con.sql(
            """
            SELECT
                segment,
                COUNT(*) AS customer_count,
                ROUND(AVG(recency_days), 1) AS avg_recency_days,
                ROUND(AVG(frequency), 1) AS avg_frequency,
                ROUND(SUM(monetary), 2) AS total_monetary
            FROM analytics_rfm_customers
            GROUP BY segment
            ORDER BY total_monetary DESC
            """
        ).to_arrow_table()
    )

    con.close()
    elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    rfm_summary.write_csv(REPORTS_DIR / "rfm_summary.csv")

    return {
        "total_identified_customers": int(rfm_summary.select(pl.col("customer_count").sum()).item()),
        "segments": rfm_summary.to_dicts(),
        "query_time_ms": elapsed_ms,
    }


if __name__ == "__main__":
    res = run_rfm_segmentation()
    print("=== RFM SEGMENTATION SUMMARY ===")
    print(json.dumps(res, indent=2, ensure_ascii=False))
