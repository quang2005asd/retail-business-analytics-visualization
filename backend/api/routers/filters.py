"""Router cung cấp các tùy chọn bộ lọc (quốc gia, nhóm hàng, khoảng ngày)."""

from __future__ import annotations

from fastapi import APIRouter

from backend.api.db import execute_one, execute_query
from backend.api.schemas import FilterOptionsResponse

router = APIRouter(prefix="/filters", tags=["Filters"])


@router.get("/options", response_model=FilterOptionsResponse)
def get_filter_options() -> FilterOptionsResponse:
    """Lấy danh sách quốc gia, nhóm hàng thật và khoảng ngày có dữ liệu trong kho."""
    countries = [
        row[0]
        for row in execute_query("SELECT country FROM dim_region ORDER BY country ASC")
    ]
    categories = [
        row[0]
        for row in execute_query(
            "SELECT DISTINCT category FROM dim_product WHERE NOT is_non_product ORDER BY category ASC"
        )
    ]
    date_bounds = execute_one("SELECT MIN(full_date), MAX(full_date) FROM dim_date")
    min_date, max_date = date_bounds[0], date_bounds[1]

    return FilterOptionsResponse(
        countries=countries,
        categories=categories,
        min_date=min_date,
        max_date=max_date,
    )
