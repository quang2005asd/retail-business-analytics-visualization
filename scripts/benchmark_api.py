"""Script đo hiệu năng API (N = 100 lượt lọc ngẫu nhiên mỗi endpoint) và xuất reports/benchmark_api.csv."""

from __future__ import annotations

import csv
import ctypes
import json
import os
import platform
import random
import statistics
import sys
import time
from datetime import date, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.api.main import app  # noqa: E402

REPORTS_DIR = PROJECT_ROOT / "reports"
N_ITERATIONS = 100
RANDOM_SEED = 20261230


class _MemoryStatusEx(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def get_machine_specs() -> dict:
    """Thu thập thông số phần cứng thực tế của máy chạy benchmark."""
    total_ram_gb = None
    if os.name == "nt":
        mem = _MemoryStatusEx()
        mem.dwLength = ctypes.sizeof(_MemoryStatusEx)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):
            total_ram_gb = round(mem.ullTotalPhys / (1024**3), 2)

    return {
        "os": platform.platform(),
        "processor": platform.processor(),
        "cpu_logical_cores": os.cpu_count(),
        "total_ram_gb": total_ram_gb,
        "python_version": platform.python_version(),
        "iterations_per_endpoint": N_ITERATIONS,
        "random_seed": RANDOM_SEED,
    }


def percentile(sorted_values: list[float], pct: float) -> float:
    """Tính phân vị (p50, p95) theo nội suy tuyến tính trên danh sách đã sắp xếp."""
    if not sorted_values:
        return 0.0
    k = (len(sorted_values) - 1) * (pct / 100.0)
    f = int(k)
    c = min(f + 1, len(sorted_values) - 1)
    if f == c:
        return sorted_values[f]
    return sorted_values[f] + (sorted_values[c] - sorted_values[f]) * (k - f)


def generate_random_filters(
    rng: random.Random,
    countries: list[str],
    categories: list[str],
    min_d: date,
    max_d: date,
) -> dict[str, str]:
    """Sinh tổ hợp bộ lọc ngẫu nhiên hợp lệ để mô phỏng thao tác lọc chéo thực tế."""
    params: dict[str, str] = {}
    if rng.random() < 0.7:
        total_days = (max_d - min_d).days
        offset1 = rng.randint(0, max(1, total_days - 30))
        offset2 = rng.randint(offset1 + 1, total_days)
        params["date_from"] = (min_d + timedelta(days=offset1)).isoformat()
        params["date_to"] = (min_d + timedelta(days=offset2)).isoformat()
    if rng.random() < 0.5:
        params["country"] = rng.choice(countries)
    if rng.random() < 0.5:
        params["category"] = rng.choice(categories)
    return params


def run_benchmark() -> None:
    """Chạy benchmark N=100 lần cho từng endpoint và lưu kết quả ra CSV/JSON."""
    client = TestClient(app)
    rng = random.Random(RANDOM_SEED)

    # Warm-up 1 lần khởi tạo kết nối DuckDB read-only
    assert client.get("/health").status_code == 200
    opts = client.get("/filters/options").json()
    countries = opts["countries"]
    categories = opts["categories"]
    min_d = date.fromisoformat(opts["min_date"])
    max_d = date.fromisoformat(opts["max_date"])

    filter_cases = [
        generate_random_filters(rng, countries, categories, min_d, max_d)
        for _ in range(N_ITERATIONS)
    ]

    endpoints = [
        ("/kpi", {}),
        ("/revenue/trend", {"granularity": "month"}),
        ("/abc", {}),
        ("/rfm", {}),
        ("/filters/options", None),
    ]

    results = []
    for path, base_params in endpoints:
        latencies_ms: list[float] = []
        for i in range(N_ITERATIONS):
            if base_params is None:
                req_params = {}
            else:
                req_params = {**base_params, **filter_cases[i]}
            t0 = time.perf_counter()
            resp = client.get(path, params=req_params)
            elapsed = (time.perf_counter() - t0) * 1000.0
            assert resp.status_code == 200, f"{path} failed: {resp.text}"
            latencies_ms.append(elapsed)

        latencies_ms.sort()
        p50 = round(percentile(latencies_ms, 50), 2)
        p95 = round(percentile(latencies_ms, 95), 2)
        results.append(
            {
                "endpoint": path,
                "n": N_ITERATIONS,
                "min_ms": round(latencies_ms[0], 2),
                "mean_ms": round(statistics.mean(latencies_ms), 2),
                "p50_ms": p50,
                "p95_ms": p95,
                "max_ms": round(latencies_ms[-1], 2),
                "meets_1500ms_target": p95 <= 1500.0,
            }
        )

    specs = get_machine_specs()
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)

    csv_path = REPORTS_DIR / "benchmark_api.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(results[0].keys()))
        writer.writeheader()
        writer.writerows(results)

    info_path = REPORTS_DIR / "benchmark_machine_info.json"
    info_path.write_text(
        json.dumps({"machine": specs, "results": results}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    print("=== BENCHMARK MACHINE SPECS ===")
    print(json.dumps(specs, indent=2, ensure_ascii=False))
    print("\n=== API BENCHMARK RESULTS (N=100) ===")
    print(json.dumps(results, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    run_benchmark()
