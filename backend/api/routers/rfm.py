"""Router phân khúc khách hàng RFM với ngưỡng tham số hóa và xử lý hòa điểm Frequency."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from backend.api.db import build_filter_clause, execute_one, execute_query
from backend.api.schemas import FilterParams, RfmResponse, RfmSegmentItem

router = APIRouter(tags=["RFM"])


@router.get("/rfm", response_model=RfmResponse)
def get_rfm_segments(
    vip_r_min: int = Query(default=4, ge=1, le=5, description="Ngưỡng R tối thiểu cho VIP / Champions"),
    vip_f_min: int = Query(default=4, ge=1, le=5, description="Ngưỡng F tối thiểu cho VIP / Champions"),
    vip_m_min: int = Query(default=4, ge=1, le=5, description="Ngưỡng M tối thiểu cho VIP / Champions"),
    at_risk_r_max: int = Query(default=2, ge=1, le=5, description="Ngưỡng R tối đa cho nhóm At-Risk VIP"),
    filters: FilterParams = Depends(),
) -> RfmResponse:
    """Tính phân khúc khách hàng RFM theo bộ lọc, xử lý hòa điểm Frequency bằng ngưỡng cố định."""
    where_sql, params = build_filter_clause(
        filters.date_from, filters.date_to, filters.country, filters.category
    )
    where_with_cust = (
        f"{where_sql} AND c.is_identified = TRUE"
        if where_sql
        else "WHERE c.is_identified = TRUE"
    )

    # Tham số ngưỡng cho CASE phân khúc được truyền qua bind parameters (?)
    query_params = [
        *params,
        vip_r_min,
        vip_f_min,
        vip_m_min,
        at_risk_r_max,
        vip_f_min,
        vip_m_min,
    ]

    rows = execute_query(
        f"""
        WITH filtered_sales AS (
            SELECT
                f.customer_key,
                f.invoice_no,
                f.is_return,
                f.line_amount,
                d.full_date
            FROM fact_sales f
            JOIN dim_date d ON f.date_key = d.date_key
            JOIN dim_product p ON f.product_key = p.product_key
            JOIN dim_region r ON f.region_key = r.region_key
            JOIN dim_customer c ON f.customer_key = c.customer_key
            {where_with_cust}
        ),
        snapshot AS (
            SELECT MAX(full_date) AS max_date
            FROM filtered_sales
            WHERE NOT is_return
        ),
        customer_agg AS (
            SELECT
                customer_key,
                DATEDIFF('day', MAX(CASE WHEN NOT is_return THEN full_date END), (SELECT max_date FROM snapshot)) AS recency_days,
                COUNT(DISTINCT CASE WHEN NOT is_return THEN invoice_no END) AS frequency,
                ROUND(SUM(line_amount), 2) AS monetary
            FROM filtered_sales
            GROUP BY customer_key
            HAVING COUNT(DISTINCT CASE WHEN NOT is_return THEN invoice_no END) > 0
               AND SUM(line_amount) > 0
        ),
        scored AS (
            SELECT
                *,
                6 - NTILE(5) OVER (ORDER BY recency_days ASC, monetary DESC) AS r_score,
                CASE
                    WHEN frequency = 1 THEN 1
                    WHEN frequency = 2 THEN 2
                    WHEN frequency BETWEEN 3 AND 4 THEN 3
                    WHEN frequency BETWEEN 5 AND 9 THEN 4
                    ELSE 5
                END AS f_score,
                NTILE(5) OVER (ORDER BY monetary ASC, frequency ASC) AS m_score
            FROM customer_agg
        ),
        segmented AS (
            SELECT
                *,
                CASE
                    WHEN r_score >= ? AND f_score >= ? AND m_score >= ? THEN 'VIP / Champions'
                    WHEN r_score <= ? AND f_score >= ? AND m_score >= ? THEN 'At-Risk VIP'
                    WHEN r_score >= 3 AND f_score >= 3 THEN 'Loyal'
                    WHEN r_score >= 4 AND f_score <= 2 THEN 'New / Potential'
                    WHEN r_score <= 2 AND f_score <= 2 THEN 'Hibernating'
                    ELSE 'Needs Attention'
                END AS segment
            FROM scored
        )
        SELECT
            segment,
            COUNT(*) AS customer_count,
            ROUND(AVG(recency_days), 1) AS avg_recency_days,
            ROUND(AVG(frequency), 1) AS avg_frequency,
            ROUND(SUM(monetary), 2) AS total_monetary
        FROM segmented
        GROUP BY segment
        ORDER BY total_monetary DESC
        """,
        query_params,
    )

    raw_id_count = execute_one(
        "SELECT COUNT(*) FROM dim_customer WHERE is_identified = TRUE"
    )[0]

    segments = [
        RfmSegmentItem(
            segment=str(r[0]),
            customer_count=int(r[1]),
            avg_recency_days=float(r[2]),
            avg_frequency=float(r[3]),
            total_monetary=float(r[4]),
        )
        for r in rows
    ]

    return RfmResponse(
        total_identified_customers=sum(s.customer_count for s in segments),
        raw_identified_ids_in_dim=int(raw_id_count),
        frequency_tie_handling=(
            "Xử lý hòa điểm Frequency bằng ngưỡng cố định (1->1, 2->2, 3-4->3, 5-9->4, >=10->5) "
            "để khách cùng số đơn luôn nhận cùng điểm F."
        ),
        customer_count_explanation=(
            "dim_customer có 4.371 mã khách định danh (+1 UNKNOWN = 4.372), nhưng chỉ ~4.319-4.338 khách "
            "được chấm điểm RFM vì các mã chỉ phát sinh đơn hủy/hoàn trả hoặc có tổng chi tiêu thuần <= 0 bị loại khỏi RFM."
        ),
        thresholds={
            "vip_r_min": vip_r_min,
            "vip_f_min": vip_f_min,
            "vip_m_min": vip_m_min,
            "at_risk_r_max": at_risk_r_max,
        },
        segments=segments,
    )
