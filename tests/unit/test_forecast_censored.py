from __future__ import annotations

import ast
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from app.services.forecast_engine import (
    compute_sku_forecast_from_states,
    compute_winsorization_cap,
)


def _make_state(
    snap_date: date,
    sold: str,
    lost: str = "0.000",
    *,
    opening: str = "10.000",
    received: str = "0.000",
    oos: bool = False,
):
    return SimpleNamespace(
        snapshot_date=snap_date,
        opening_stock=Decimal(opening),
        units_sold=Decimal(sold),
        units_received=Decimal(received),
        lost_sales_qty=Decimal(lost),
        was_out_of_stock=oos,
    )


def test_zero_float_and_zero_llm_in_forecast_modules():
    for path_str in (
        "app/services/forecast_engine.py",
        "app/services/intermittent_forecast.py",
        "app/routes/intelligence.py",
        "scripts/backtest_forecasts.py",
    ):
        src = Path(path_str).read_text(encoding="utf-8")
        tree = ast.parse(src)
        float_calls = [
            node.lineno
            for node in ast.walk(tree)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "float"
        ]
        assert float_calls == [], f"Forbidden float() in {path_str}: {float_calls}"
        assert "gemini" not in src.lower() and "anthropic" not in src.lower()


def test_censored_velocity_oos_days_and_lost_sales_exclusion():
    """
    Required Phase 4 override tests:
    1) 4 days @ 10 units + 3 OOS days -> 10.0000/day (never diluted by OOS days).
    2) Same 4 days @ 10 + 3 OOS days with 6 lost units logged ON the OOS days -> STILL 10.0000/day.
    3) Lost sales logged on an IN-STOCK day (sold=10 or opening>0) enter with alpha=0.80 dampening.
    """
    ref = date(2026, 12, 10)

    # Case 1: 4 in-stock days @ 10 + 3 fully OOS days
    rows_1 = [
        _make_state(ref - timedelta(days=6), "10.000"),
        _make_state(ref - timedelta(days=5), "10.000"),
        _make_state(ref - timedelta(days=4), "0.000", opening="0.000", oos=True),
        _make_state(ref - timedelta(days=3), "0.000", opening="0.000", oos=True),
        _make_state(ref - timedelta(days=2), "0.000", opening="0.000", oos=True),
        _make_state(ref - timedelta(days=1), "10.000"),
        _make_state(ref, "10.000"),
    ]
    res_1 = compute_sku_forecast_from_states(rows_1, ref, Decimal("50.000"))
    assert res_1["rolling_7d_velocity"] == Decimal("10.0000")
    assert res_1["censored_daily_velocity"] == Decimal("10.0000")
    assert res_1["days_until_stockout"] == Decimal("5.00")

    # Case 2: 6 lost units logged ON the 3 fully-OOS days -> MUST still equal 10.0000/day
    rows_2 = [
        _make_state(ref - timedelta(days=6), "10.000"),
        _make_state(ref - timedelta(days=5), "10.000"),
        _make_state(ref - timedelta(days=4), "0.000", lost="2.000", opening="0.000", oos=True),
        _make_state(ref - timedelta(days=3), "0.000", lost="2.000", opening="0.000", oos=True),
        _make_state(ref - timedelta(days=2), "0.000", lost="2.000", opening="0.000", oos=True),
        _make_state(ref - timedelta(days=1), "10.000"),
        _make_state(ref, "10.000"),
    ]
    res_2 = compute_sku_forecast_from_states(rows_2, ref, Decimal("50.000"))
    assert res_2["rolling_7d_velocity"] == Decimal("10.0000")
    assert res_2["censored_daily_velocity"] == Decimal("10.0000")

    # Case 3: In-stock stockout day (sold 10, ran out mid-day, 5 lost sales) -> (40 + 0.8*5)/4 = 11.0000
    rows_3 = [
        _make_state(ref - timedelta(days=3), "10.000", lost="0.000", opening="20.000", oos=False),
        _make_state(ref - timedelta(days=2), "10.000", lost="0.000", opening="10.000", oos=False),
        _make_state(ref - timedelta(days=1), "10.000", lost="5.000", opening="10.000", oos=True),
        _make_state(ref, "10.000", lost="0.000", opening="10.000", oos=False),
    ]
    res_3 = compute_sku_forecast_from_states(rows_3, ref, Decimal("55.000"))
    assert res_3["rolling_7d_velocity"] == Decimal("11.0000")
    assert res_3["days_until_stockout"] == Decimal("5.00")


def test_winsorization_p95_and_small_sample_median_fallback():
    # < 7 non-zero days: median([2, 3, 4, 100]) = 3.5 -> cap = 14.0000
    cap_small = compute_winsorization_cap([Decimal("2"), Decimal("3"), Decimal("4"), Decimal("100")])
    assert cap_small == Decimal("14.0000")

    # >= 7 non-zero days: P95 clamps extreme bulk wedding order outlier
    ref = date(2026, 12, 10)
    rows = [
        _make_state(ref - timedelta(days=i), "100.000" if i == 1 else "5.000")
        for i in range(9, -1, -1)
    ]
    res = compute_sku_forecast_from_states(rows, ref, Decimal("100.000"))
    # Without winsorization velocity would spike well above 18/day; winsorization clamps spike
    assert res["censored_daily_velocity"] < Decimal("15.0000")


def test_zero_demand_days_until_stockout_guard():
    ref = date(2026, 12, 10)
    rows = [_make_state(ref - timedelta(days=i), "0.000", opening="10.000", oos=False) for i in range(6, -1, -1)]
    res = compute_sku_forecast_from_states(rows, ref, Decimal("10.000"))
    assert res["censored_daily_velocity"] == Decimal("0.0000")
    assert res["days_until_stockout"] == Decimal("999.00")
    assert res["stockout_risk"] == "NO_RECENT_DEMAND"
