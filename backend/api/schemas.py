"""Các lược đồ Pydantic (Request/Response Schemas) cho tầng API FastAPI."""

from __future__ import annotations

from datetime import date
from typing import Literal

from fastapi import Query
from pydantic import BaseModel, Field


class ErrorDetail(BaseModel):
    code: str
    message: str


class ErrorResponse(BaseModel):
    error: ErrorDetail


class HealthResponse(BaseModel):
    status: str
    database: str
    fact_sales_rows: int


class FilterParams:
    """Nhóm tham số lọc chéo dùng chung cho các endpoint phân tích."""

    def __init__(
        self,
        date_from: date | None = Query(default=None, description="Ngày bắt đầu (YYYY-MM-DD)"),
        date_to: date | None = Query(default=None, description="Ngày kết thúc (YYYY-MM-DD)"),
        country: str | None = Query(default=None, min_length=1, max_length=100, description="Tên quốc gia"),
        category: str | None = Query(default=None, min_length=1, max_length=100, description="Nhóm ngành hàng"),
    ) -> None:
        if date_from is not None and date_to is not None and date_from > date_to:
            from fastapi import HTTPException

            raise HTTPException(
                status_code=422,
                detail={"code": "INVALID_DATE_RANGE", "message": "date_from phải nhỏ hơn hoặc bằng date_to."},
            )
        self.date_from = date_from
        self.date_to = date_to
        self.country = country
        self.category = category


class KpiResponse(BaseModel):
    net_revenue: float
    gross_revenue: float
    returns_value: float
    valid_orders: int
    aov_gross: float
    simulated_gross_profit: float
    gross_profit_note: str
    return_rate_by_value_pct: float
    return_rate_note: str
    physical_products_return_rate_by_value_pct: float


class TrendPoint(BaseModel):
    period: str
    gross_revenue: float
    returns_value: float
    net_revenue: float
    valid_orders: int


class TrendResponse(BaseModel):
    granularity: Literal["day", "week", "month"]
    points: list[TrendPoint]


class AbcClassItem(BaseModel):
    abc_class: str
    sku_count: int
    sku_pct: float
    total_revenue: float
    revenue_pct: float


class AbcReconciliation(BaseModel):
    abc_basis: str
    abc_base_net_revenue: float
    non_product_fees_net_revenue: float
    excluded_non_positive_sku_net_revenue: float
    sum_of_parts: float
    system_total_net_revenue: float
    reconciled_100pct: bool


class AbcResponse(BaseModel):
    total_positive_skus: int
    total_positive_revenue: float
    classes: list[AbcClassItem]
    reconciliation: AbcReconciliation


class RfmSegmentItem(BaseModel):
    segment: str
    customer_count: int
    avg_recency_days: float
    avg_frequency: float
    total_monetary: float


class RfmResponse(BaseModel):
    total_identified_customers: int
    raw_identified_ids_in_dim: int
    frequency_tie_handling: str
    customer_count_explanation: str
    thresholds: dict[str, int] = Field(...)
    segments: list[RfmSegmentItem]


class FilterOptionsResponse(BaseModel):
    countries: list[str]
    categories: list[str]
    min_date: date
    max_date: date
