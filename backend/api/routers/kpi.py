"""Router cung cấp các chỉ số KPI tổng quan có lọc chéo trên DuckDB Star Schema."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from backend.api.db import build_filter_clause, execute_one
from backend.api.schemas import FilterParams, KpiResponse

router = APIRouter(tags=["KPI"])


@router.get("/kpi", response_model=KpiResponse)
def get_kpi(filters: FilterParams = Depends()) -> KpiResponse:
    """Tính toán bộ chỉ số KPI bán lẻ (doanh thu thuần, số đơn, AOV, lợi nhuận gộp giả định, tỷ lệ hoàn theo giá trị)."""
    where_sql, params = build_filter_clause(
        filters.date_from, filters.date_to, filters.country, filters.category
    )

    row = execute_one(
        f"""
        SELECT
            ROUND(COALESCE(SUM(f.line_amount), 0), 2) AS net_revenue,
            ROUND(COALESCE(SUM(CASE WHEN NOT f.is_return THEN f.line_amount ELSE 0 END), 0), 2) AS gross_revenue,
            ROUND(COALESCE(SUM(CASE WHEN f.is_return THEN f.line_amount ELSE 0 END), 0), 2) AS returns_value,
            COUNT(DISTINCT CASE WHEN NOT f.is_return THEN f.invoice_no END) AS valid_orders,
            ROUND(COALESCE(SUM(CASE WHEN NOT p.is_non_product THEN f.gross_profit ELSE 0 END), 0), 2) AS simulated_gross_profit,
            ROUND(COALESCE(SUM(CASE WHEN NOT f.is_return AND NOT p.is_non_product THEN f.line_amount ELSE 0 END), 0), 2) AS prod_gross,
            ROUND(COALESCE(SUM(CASE WHEN f.is_return AND NOT p.is_non_product THEN f.line_amount ELSE 0 END), 0), 2) AS prod_returns
        FROM fact_sales f
        JOIN dim_date d ON f.date_key = d.date_key
        JOIN dim_product p ON f.product_key = p.product_key
        JOIN dim_region r ON f.region_key = r.region_key
        {where_sql}
        """,
        params,
    )

    net_rev, gross_rev, returns_val, valid_orders, gross_profit, prod_gross, prod_returns = (
        float(row[0]),
        float(row[1]),
        float(row[2]),
        int(row[3]),
        float(row[4]),
        float(row[5]),
        float(row[6]),
    )

    aov_gross = round(gross_rev / valid_orders, 2) if valid_orders > 0 else 0.0
    return_rate_all = round(abs(returns_val) / gross_rev * 100, 2) if gross_rev > 0 else 0.0
    return_rate_prod = round(abs(prod_returns) / prod_gross * 100, 2) if prod_gross > 0 else 0.0

    return KpiResponse(
        net_revenue=net_rev,
        gross_revenue=gross_rev,
        returns_value=returns_val,
        valid_orders=valid_orders,
        aov_gross=aov_gross,
        simulated_gross_profit=gross_profit,
        gross_profit_note="Lợi nhuận gộp giả định mô phỏng theo cost_ratio từng nhóm hàng (không tính mã phi sản phẩm).",
        return_rate_by_value_pct=return_rate_all,
        return_rate_note="Tỷ lệ hoàn tính theo giá trị (|Giá trị hoàn trả| / Doanh thu gộp * 100%).",
        physical_products_return_rate_by_value_pct=return_rate_prod,
    )
