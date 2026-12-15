"""ETL Data Quality Audit & DuckDB RFM Prototype for UCI Online Retail (#352).

Implements the 72-hour kickstart pipeline:
1. Reads raw UCI Online Retail dataset (541,909 rows).
2. Audits and separates:
   - Cancellations / returns (InvoiceNo starts with 'C' or Quantity < 0)
   - Invalid unit prices (UnitPrice <= 0)
   - Exact duplicate rows
   - Missing CustomerID rows (retained for revenue/ABC, excluded from RFM)
3. Loads cleaned tables into DuckDB and verifies net revenue independently.
4. Runs RFM quantile scoring (1-5) in DuckDB and measures execution time (ms).
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import duckdb
import polars as pl

PROJECT_ROOT = Path(__file__).resolve().parents[2]
RAW_XLSX = PROJECT_ROOT / "data" / "raw" / "Online Retail.xlsx"
RAW_CSV = PROJECT_ROOT / "data" / "raw" / "Online_Retail.csv"
DB_PATH = PROJECT_ROOT / "data" / "processed" / "retail_clean.duckdb"
REPORTS_DIR = PROJECT_ROOT / "reports"


def load_raw_data() -> pl.DataFrame:
    """Load raw UCI Online Retail dataset from Excel or CSV."""
    if RAW_CSV.exists():
        return pl.read_csv(
            RAW_CSV,
            schema_overrides={
                "InvoiceNo": pl.Utf8,
                "StockCode": pl.Utf8,
                "Description": pl.Utf8,
                "Quantity": pl.Int64,
                "UnitPrice": pl.Float64,
                "CustomerID": pl.Utf8,
                "Country": pl.Utf8,
            },
            try_parse_dates=True,
        )
    if RAW_XLSX.exists():
        df = pl.read_excel(
            RAW_XLSX,
            schema_overrides={
                "InvoiceNo": pl.Utf8,
                "StockCode": pl.Utf8,
                "Description": pl.Utf8,
                "Quantity": pl.Int64,
                "UnitPrice": pl.Float64,
                "CustomerID": pl.Utf8,
                "Country": pl.Utf8,
            },
        )
        return df
    raise FileNotFoundError(
        f"Dataset not found at {RAW_XLSX} or {RAW_CSV}. "
        "Please download UCI Online Retail (#352) first."
    )


def run_etl_audit(df: pl.DataFrame) -> tuple[dict, pl.DataFrame, pl.DataFrame]:
    """Audit raw data quality and split valid sales from cancellations/errors."""
    total_raw_rows = df.height

    # Flag each data quality dimension on raw rows
    df_flagged = df.with_columns(
        is_exact_duplicate=df.is_duplicated(),
        is_cancellation=(
            pl.col("InvoiceNo").str.starts_with("C").fill_null(False)
            | (pl.col("Quantity") < 0)
        ),
        is_invalid_price=(pl.col("UnitPrice") <= 0) | pl.col("UnitPrice").is_null(),
        is_missing_customer=pl.col("CustomerID").is_null() | (pl.col("CustomerID") == ""),
        line_amount=(pl.col("Quantity") * pl.col("UnitPrice")),
    )

    exact_duplicate_rows = df_flagged.filter(pl.col("is_exact_duplicate")).height
    cancellation_rows = df_flagged.filter(pl.col("is_cancellation")).height
    invalid_price_rows = df_flagged.filter(
        ~pl.col("is_cancellation") & pl.col("is_invalid_price")
    ).height
    missing_customer_raw_rows = df_flagged.filter(pl.col("is_missing_customer")).height

    # Deduplicate after counting duplicates for transparent reporting
    df_dedup = df_flagged.unique(maintain_order=True)
    duplicates_removed = total_raw_rows - df_dedup.height

    # Split into valid sales vs returns/cancellations (with valid unit price)
    valid_sales = df_dedup.filter(~pl.col("is_cancellation") & ~pl.col("is_invalid_price"))
    returns_df = df_dedup.filter(pl.col("is_cancellation") & ~pl.col("is_invalid_price"))

    valid_sales_missing_cid = valid_sales.filter(pl.col("is_missing_customer")).height
    valid_sales_with_cid = valid_sales.filter(~pl.col("is_missing_customer")).height

    gross_revenue = float(valid_sales.select(pl.col("line_amount").sum()).item() or 0.0)
    returns_value = float(returns_df.select(pl.col("line_amount").sum()).item() or 0.0)
    net_revenue = gross_revenue + returns_value  # returns_value is negative

    valid_orders = valid_sales.select(pl.col("InvoiceNo").n_unique()).item()
    return_orders = returns_df.select(pl.col("InvoiceNo").n_unique()).item()
    aov = gross_revenue / valid_orders if valid_orders else 0.0
    return_rate_pct = (abs(returns_value) / gross_revenue * 100.0) if gross_revenue else 0.0

    audit_report = {
        "dataset": "UCI Online Retail (Dataset ID #352)",
        "total_raw_rows": total_raw_rows,
        "exact_duplicate_rows_involved": exact_duplicate_rows,
        "duplicate_rows_removed": duplicates_removed,
        "rows_after_dedup": df_dedup.height,
        "cancellation_or_negative_qty_rows": cancellation_rows,
        "invalid_unit_price_rows": invalid_price_rows,
        "missing_customer_id_raw_rows": missing_customer_raw_rows,
        "missing_customer_id_raw_pct": round(missing_customer_raw_rows / total_raw_rows * 100, 2),
        "valid_sales_rows": valid_sales.height,
        "valid_sales_with_customer_id": valid_sales_with_cid,
        "valid_sales_missing_customer_id": valid_sales_missing_cid,
        "valid_orders_count": valid_orders,
        "return_orders_count": return_orders,
        "gross_revenue": round(gross_revenue, 2),
        "returns_value": round(returns_value, 2),
        "net_revenue": round(net_revenue, 2),
        "aov_gross": round(aov, 2),
        "return_rate_pct": round(return_rate_pct, 2),
    }

    return audit_report, valid_sales, returns_df


def load_to_duckdb_and_verify(
    valid_sales: pl.DataFrame, returns_df: pl.DataFrame, polars_net_revenue: float
) -> dict:
    """Persist cleaned tables to DuckDB and independently verify Net Revenue & RFM."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    if DB_PATH.exists():
        DB_PATH.unlink()

    con = duckdb.connect(str(DB_PATH))
    con.register("valid_sales_arrow", valid_sales.to_arrow())
    con.register("returns_arrow", returns_df.to_arrow())

    con.execute("CREATE TABLE stg_valid_sales AS SELECT * FROM valid_sales_arrow")
    con.execute("CREATE TABLE stg_returns AS SELECT * FROM returns_arrow")

    # Independent SQL verification of Net Revenue
    db_gross = con.execute("SELECT COALESCE(SUM(line_amount), 0) FROM stg_valid_sales").fetchone()[0]
    db_returns = con.execute("SELECT COALESCE(SUM(line_amount), 0) FROM stg_returns").fetchone()[0]
    db_net = round(float(db_gross + db_returns), 2)

    # RFM query with timing
    t0 = time.perf_counter()
    con.execute(
        """
        CREATE TABLE rfm_customers AS
        WITH snapshot AS (
            SELECT MAX(InvoiceDate) AS max_date FROM stg_valid_sales
        ),
        customer_agg AS (
            SELECT
                CustomerID,
                DATEDIFF('day', MAX(InvoiceDate), (SELECT max_date FROM snapshot)) AS recency_days,
                COUNT(DISTINCT InvoiceNo) AS frequency,
                ROUND(SUM(line_amount), 2) AS monetary
            FROM stg_valid_sales
            WHERE NOT is_missing_customer
            GROUP BY CustomerID
            HAVING SUM(line_amount) > 0
        ),
        scored AS (
            SELECT
                CustomerID,
                recency_days,
                frequency,
                monetary,
                6 - NTILE(5) OVER (ORDER BY recency_days ASC) AS r_score,
                NTILE(5) OVER (ORDER BY frequency ASC) AS f_score,
                NTILE(5) OVER (ORDER BY monetary ASC) AS m_score
            FROM customer_agg
        )
        SELECT
            *,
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
    rfm_elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)

    rfm_summary = pl.from_arrow(
        con.sql(
            """
            SELECT
                segment,
                COUNT(*) AS customer_count,
                ROUND(AVG(recency_days), 1) AS avg_recency_days,
                ROUND(AVG(frequency), 1) AS avg_frequency,
                ROUND(SUM(monetary), 2) AS total_monetary
            FROM rfm_customers
            GROUP BY segment
            ORDER BY total_monetary DESC
            """
        ).to_arrow_table()
    )

    con.close()

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    rfm_summary.write_csv(REPORTS_DIR / "rfm_summary.csv")

    return {
        "duckdb_net_revenue": db_net,
        "matches_polars_100pct": abs(db_net - polars_net_revenue) < 0.01,
        "rfm_query_time_ms": rfm_elapsed_ms,
        "rfm_total_customers": int(rfm_summary.select(pl.col("customer_count").sum()).item()),
    }


def main() -> None:
    t_start = time.perf_counter()
    print("[1/4] Loading raw UCI Online Retail (#352)...")
    raw_df = load_raw_data()

    print("[2/4] Running ETL Data Quality Audit...")
    audit_report, valid_sales, returns_df = run_etl_audit(raw_df)

    print("[3/4] Loading DuckDB & running RFM Quantile Scoring...")
    db_metrics = load_to_duckdb_and_verify(
        valid_sales, returns_df, audit_report["net_revenue"]
    )
    audit_report["duckdb_verification"] = db_metrics
    audit_report["total_pipeline_time_ms"] = round((time.perf_counter() - t_start) * 1000, 2)

    print("[4/4] Writing audit reports...")
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    report_path = REPORTS_DIR / "etl_audit_report.json"
    report_path.write_text(json.dumps(audit_report, indent=2, ensure_ascii=False), encoding="utf-8")

    summary_rows = [{"metric": k, "value": str(v)} for k, v in audit_report.items() if k != "duckdb_verification"]
    pl.DataFrame(summary_rows).write_csv(REPORTS_DIR / "etl_audit_summary.csv")

    print("\n=== ETL AUDIT REPORT ===")
    print(json.dumps(audit_report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
