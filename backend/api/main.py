"""Điểm khởi chạy ứng dụng FastAPI chỉ đọc cho hệ thống phân tích bán lẻ."""

from __future__ import annotations

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.api.db import execute_one
from backend.api.routers import abc, filters, kpi, revenue, rfm
from backend.api.schemas import HealthResponse

app = FastAPI(
    title="Retail Business Analytics & Interactive Visualization API",
    description="API OLAP chỉ đọc trên DuckDB Star Schema cho dữ liệu UCI Online Retail (#352).",
    version="0.3.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["GET"],
    allow_headers=["*"],
)


@app.exception_handler(HTTPException)
async def http_exception_handler(_: Request, exc: HTTPException) -> JSONResponse:
    """Chuẩn hóa phản hồi lỗi HTTPException theo cấu trúc {error: {code, message}}."""
    if isinstance(exc.detail, dict) and "code" in exc.detail and "message" in exc.detail:
        payload = {"error": {"code": exc.detail["code"], "message": exc.detail["message"]}}
    else:
        payload = {"error": {"code": f"HTTP_{exc.status_code}", "message": str(exc.detail)}}
    return JSONResponse(status_code=exc.status_code, content=payload)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    """Chuẩn hóa lỗi kiểm tra tham số đầu vào (422) theo cấu trúc {error: {code, message}}."""
    first_err = exc.errors()[0] if exc.errors() else {}
    loc = ".".join(str(x) for x in first_err.get("loc", []))
    msg = first_err.get("msg", "Tham số đầu vào không hợp lệ.")
    return JSONResponse(
        status_code=422,
        content={"error": {"code": "VALIDATION_ERROR", "message": f"{loc}: {msg}"}},
    )


@app.exception_handler(FileNotFoundError)
async def file_not_found_handler(_: Request, exc: FileNotFoundError) -> JSONResponse:
    """Trả về lỗi 404 nếu chưa có cơ sở dữ liệu DuckDB."""
    return JSONResponse(
        status_code=404,
        content={"error": {"code": "DATABASE_NOT_FOUND", "message": str(exc)}},
    )


@app.get("/health", response_model=HealthResponse, tags=["System"])
def health_check() -> HealthResponse:
    """Kiểm tra trạng thái kết nối tới kho dữ liệu DuckDB."""
    row = execute_one("SELECT COUNT(*) FROM fact_sales")
    return HealthResponse(
        status="ok",
        database="duckdb (read-only)",
        fact_sales_rows=int(row[0]),
    )


app.include_router(filters.router)
app.include_router(kpi.router)
app.include_router(revenue.router)
app.include_router(abc.router)
app.include_router(rfm.router)
