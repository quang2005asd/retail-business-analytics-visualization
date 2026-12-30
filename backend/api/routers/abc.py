"""Router phân tích danh mục sản phẩm ABC/Pareto có bộ lọc và đối soát doanh thu."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from backend.api.db import build_filter_clause, execute_one, execute_query
from backend.api.schemas import AbcClassItem, AbcReconciliation, AbcResponse, FilterParams

router = APIRouter(tags=["ABC"])


@router.get("/abc", response_model=AbcResponse)
def get_abc_analysis(filters: FilterParams = Depends()) -> AbcResponse:
    """Phân loại sản phẩm thật A/B/C (80% - 15% - 5%) theo doanh thu thuần và trả về dòng đối soát tổng."""
    where_sql, params = build_filter_clause(
        filters.date_from, filters.date_to, filters.country, filters.category
    )

    # Tính phân loại A/B/C trên sản phẩm thật có doanh thu thuần > 0
    class_rows = execute_query(
        f"""
        WITH sku_agg AS (
            SELECT
                p.product_key,
                p.stock_code,
                ROUND(SUM(f.line_amount), 2) AS net_revenue
            FROM fact_sales f
            JOIN dim_date d ON f.date_key = d.date_key
            JOIN dim_product p ON f.product_key = p.product_key
            JOIN dim_region r ON f.region_key = r.region_key
            {where_sql}
            GROUP BY p.product_key, p.stock_code, p.is_non_product
            HAVING NOT p.is_non_product AND SUM(f.line_amount) > 0
        ),
        ranked AS (
            SELECT
                *,
                SUM(net_revenue) OVER () AS total_pos_rev,
                SUM(net_revenue) OVER (
                    ORDER BY net_revenue DESC, stock_code ASC
                    ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
                ) AS cum_rev
            FROM sku_agg
        ),
        with_prev AS (
            SELECT
                *,
                COALESCE(
                    LAG(cum_rev * 100.0 / total_pos_rev) OVER (ORDER BY net_revenue DESC, stock_code ASC),
                    0.0
                ) AS prev_cum_pct
            FROM ranked
        ),
        classified AS (
            SELECT
                net_revenue,
                CASE
                    WHEN prev_cum_pct < 80.0 THEN 'A'
                    WHEN prev_cum_pct < 95.0 THEN 'B'
                    ELSE 'C'
                END AS abc_class
            FROM with_prev
        )
        SELECT
            abc_class,
            COUNT(*) AS sku_count,
            ROUND(COUNT(*) * 100.0 / SUM(COUNT(*)) OVER (), 2) AS sku_pct,
            ROUND(SUM(net_revenue), 2) AS total_revenue,
            ROUND(SUM(net_revenue) * 100.0 / SUM(SUM(net_revenue)) OVER (), 2) AS revenue_pct
        FROM classified
        GROUP BY abc_class
        ORDER BY abc_class ASC
        """,
        params,
    )

    # Đối soát doanh thu thuần toàn hệ thống trong cùng phạm vi bộ lọc
    rec_row = execute_one(
        f"""
        WITH product_net AS (
            SELECT
                p.is_non_product,
                ROUND(SUM(f.line_amount), 2) AS sku_net_rev
            FROM fact_sales f
            JOIN dim_date d ON f.date_key = d.date_key
            JOIN dim_product p ON f.product_key = p.product_key
            JOIN dim_region r ON f.region_key = r.region_key
            {where_sql}
            GROUP BY p.product_key, p.is_non_product
        )
        SELECT
            ROUND(COALESCE(SUM(CASE WHEN NOT is_non_product AND sku_net_rev > 0 THEN sku_net_rev END), 0), 2),
            ROUND(COALESCE(SUM(CASE WHEN is_non_product THEN sku_net_rev END), 0), 2),
            ROUND(COALESCE(SUM(CASE WHEN NOT is_non_product AND sku_net_rev <= 0 THEN sku_net_rev END), 0), 2),
            ROUND(COALESCE(SUM(sku_net_rev), 0), 2)
        FROM product_net
        """,
        params,
    )

    abc_base_rev, fees_rev, excl_rev, sys_total_rev = [float(x) for x in rec_row]
    sum_parts = round(abc_base_rev + fees_rev + excl_rev, 2)

    classes = [
        AbcClassItem(
            abc_class=str(r[0]),
            sku_count=int(r[1]),
            sku_pct=float(r[2]),
            total_revenue=float(r[3]),
            revenue_pct=float(r[4]),
        )
        for r in class_rows
    ]

    return AbcResponse(
        total_positive_skus=sum(c.sku_count for c in classes),
        total_positive_revenue=round(sum(c.total_revenue for c in classes), 2),
        classes=classes,
        reconciliation=AbcReconciliation(
            abc_basis="Doanh thu thuần (bán trừ hoàn trả) của các sản phẩm thật có net_revenue > 0",
            abc_base_net_revenue=abc_base_rev,
            non_product_fees_net_revenue=fees_rev,
            excluded_non_positive_sku_net_revenue=excl_rev,
            sum_of_parts=sum_parts,
            system_total_net_revenue=sys_total_rev,
            reconciled_100pct=abs(sum_parts - sys_total_rev) < 0.01,
        ),
    )
