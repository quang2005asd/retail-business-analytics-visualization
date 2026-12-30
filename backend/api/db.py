"""Kết nối DuckDB chỉ đọc (read-only) dùng chung và bộ tạo điều kiện lọc tham số hóa."""

from __future__ import annotations

import threading
from datetime import date
from pathlib import Path
from typing import Any

import duckdb

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DB_PATH = PROJECT_ROOT / "data" / "processed" / "retail_clean.duckdb"

_lock = threading.Lock()
_connection: duckdb.DuckDBPyConnection | None = None


def get_connection() -> duckdb.DuckDBPyConnection:
    """Lấy kết nối DuckDB ở chế độ chỉ đọc (read-only) dùng chung an toàn đa luồng."""
    global _connection
    if _connection is None:
        if not DB_PATH.exists():
            raise FileNotFoundError(f"Không tìm thấy cơ sở dữ liệu DuckDB tại {DB_PATH}")
        _connection = duckdb.connect(str(DB_PATH), read_only=True)
    return _connection


def execute_query(sql: str, params: list[Any] | None = None) -> list[tuple[Any, ...]]:
    """Thực thi truy vấn SQL tham số hóa trên DuckDB và trả về toàn bộ dòng kết quả."""
    con = get_connection()
    with _lock:
        return con.execute(sql, params or []).fetchall()


def execute_one(sql: str, params: list[Any] | None = None) -> tuple[Any, ...] | None:
    """Thực thi truy vấn SQL tham số hóa trên DuckDB và trả về một dòng kết quả."""
    con = get_connection()
    with _lock:
        return con.execute(sql, params or []).fetchone()


def build_filter_clause(
    date_from: date | None = None,
    date_to: date | None = None,
    country: str | None = None,
    category: str | None = None,
    date_col: str = "d.full_date",
    country_col: str = "r.country",
    category_col: str = "p.category",
) -> tuple[str, list[Any]]:
    """Tạo mệnh đề WHERE tham số hóa (?) để chống SQL injection cho mọi API."""
    clauses: list[str] = []
    params: list[Any] = []

    if date_from is not None:
        clauses.append(f"{date_col} >= ?")
        params.append(date_from)
    if date_to is not None:
        clauses.append(f"{date_col} <= ?")
        params.append(date_to)
    if country is not None and country.strip() != "":
        clauses.append(f"{country_col} = ?")
        params.append(country.strip())
    if category is not None and category.strip() != "":
        clauses.append(f"{category_col} = ?")
        params.append(category.strip())

    where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    return where_sql, params
