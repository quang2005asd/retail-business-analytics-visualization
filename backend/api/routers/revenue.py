"""Router cung cấp chuỗi thời gian doanh thu theo ngày, tuần hoặc tháng."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Query

from backend.api.db import build_filter_clause, execute_query
from backend.api.schemas import FilterParams, TrendPoint, TrendResponse

router = APIRouter(prefix="/revenue", tags=["Revenue"])

_PERIOD_EXPR = {
    "day": "STRFTIME(d.full_date, '%Y-%m-%d')",
    "week": "STRFTIME(DATE_TRUNC('week', d.full_date), '%Y-%m-%d')",
    "month": "d.year_month",
}


@router.get("/trend", response_model=TrendResponse)
def get_revenue_trend(
    granularity: Literal["day", "week", "month"] = Query(
        default="month", description="Mức gộp thời gian: day | week | month"
    ),
    filters: FilterParams = Depends(),
) -> TrendResponse:
    """Trả về chuỗi xu hướng doanh thu gộp, hoàn trả, doanh thu thuần và số đơn hợp lệ."""
    where_sql, params = build_filter_clause(
        filters.date_from, filters.date_to, filters.country, filters.category
    )
    period_sql = _PERIOD_EXPR[granularity]

    rows = execute_query(
        f"""
        SELECT
            {period_sql} AS period,
            ROUND(COALESCE(SUM(CASE WHEN NOT f.is_return THEN f.line_amount ELSE 0 END), 0), 2) AS gross_revenue,
            ROUND(COALESCE(SUM(CASE WHEN f.is_return THEN f.line_amount ELSE 0 END), 0), 2) AS returns_value,
            ROUND(COALESCE(SUM(f.line_amount), 0), 2) AS net_revenue,
            COUNT(DISTINCT CASE WHEN NOT f.is_return THEN f.invoice_no END) AS valid_orders
        FROM fact_sales f
        JOIN dim_date d ON f.date_key = d.date_key
        JOIN dim_product p ON f.product_key = p.product_key
        JOIN dim_region r ON f.region_key = r.region_key
        {where_sql}
        GROUP BY period
        ORDER BY period ASC
        """,
        params,
    )

    points = [
        TrendPoint(
            period=str(r[0]),
            gross_revenue=float(r[1]),
            returns_value=float(r[2]),
            net_revenue=float(r[3]),
            valid_orders=int(r[4]),
        )
        for r in rows
    ]

    return TrendResponse(granularity=granularity, points=points)
