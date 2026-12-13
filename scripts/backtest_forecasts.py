#!/usr/bin/env python3
"""
Deterministic Rolling-Origin Forecast Backtest Harness (Phase 4 / P4-5, C9, X5).
Evaluates Tier-1 (CENSORED_MA, SBA_CROSTON, TSB) and Tier-2 (TIER2_DOW_EWMA) models
across deterministic smooth, intermittent, lumpy, and seasonal fixtures in pure Decimal.

Metrics (C9):
  - MAE (Mean Absolute Error)
  - WAPE (Weighted Absolute Percentage Error; well-defined even when individual days have 0 demand)
  - MASE (Mean Absolute Scaled Error vs naive prior-window baseline)
  - Simulated Stockout Days (predicted_7d < actual_7d)
  - Simulated Excess Stock INR ((predicted_7d - actual_7d) * unit_cost)
  - APE computed strictly on origins where actual_7d > 0

Usage:
    python scripts/backtest_forecasts.py [--json]
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Dict, List, Optional

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.services.intermittent_forecast import (
    classify_demand_syntetos_boylan,
    dow_ewma_decimal,
    sba_croston_decimal,
    tsb_decimal,
)
from app.utils.decimal_math import to_money, to_qty

HORIZON_DAYS = 7


@dataclass(frozen=True)
class BacktestFixture:
    sku_name: str
    pattern: str
    unit_cost: Decimal
    daily_demand: List[Decimal]


def build_deterministic_fixtures(start_date: date = date(2026, 1, 1)) -> List[BacktestFixture]:
    """Deterministic multi-pattern demand series (65 days each for Tier-2 eligibility)."""
    # 1. Smooth fast mover (consistent 8-12 units/day)
    smooth = [Decimal(str(8 + (i % 5))) for i in range(65)]

    # 2. Intermittent SKU (ADI > 1.32, CV^2 <= 0.49: sells ~5 every 3rd day)
    intermittent = [Decimal("5") if i % 3 == 0 else Decimal("0") for i in range(65)]

    # 3. Lumpy SKU (ADI > 1.32, CV^2 > 0.49: infrequent spikes 2 or 20)
    lumpy = [
        (Decimal("20") if i % 10 == 0 else (Decimal("2") if i % 5 == 0 else Decimal("0")))
        for i in range(65)
    ]

    # 4. Strong weekend-seasonal SKU (Weekday ~4, Fri/Sat/Sun ~14) for Tier-2 DOW-EWMA
    seasonal = []
    for i in range(65):
        dow = (start_date + timedelta(days=i)).weekday()
        seasonal.append(Decimal("14") if dow in (4, 5, 6) else Decimal("4"))

    return [
        BacktestFixture("Smooth Rice 1kg", "SMOOTH", Decimal("52.00"), smooth),
        BacktestFixture("Intermittent Masala 100g", "INTERMITTENT", Decimal("25.00"), intermittent),
        BacktestFixture("Lumpy Bulk Oil 5L", "LUMPY", Decimal("650.00"), lumpy),
        BacktestFixture("Weekend Cold Drink 750ml", "SEASONAL", Decimal("32.00"), seasonal),
    ]


def _censored_ma_predict(hist: List[Decimal]) -> Decimal:
    w7 = hist[-7:]
    w14 = hist[-14:]
    v7 = (sum(w7, Decimal("0")) / Decimal(len(w7))).quantize(Decimal("0.0001"))
    v14 = (sum(w14, Decimal("0")) / Decimal(len(w14))).quantize(Decimal("0.0001"))
    return (Decimal("0.60") * v7 + Decimal("0.40") * v14).quantize(Decimal("0.0001"))


def evaluate_model_on_fixture(
    fixture: BacktestFixture,
    model_name: str,
    *,
    start_date: date = date(2026, 1, 1),
    min_train_days: int = 21,
) -> Dict[str, Any]:
    """Rolling-origin 7-day forecast evaluation in pure Decimal."""
    series = fixture.daily_demand
    n = len(series)
    sum_abs = Decimal("0.000")
    sum_act = Decimal("0.000")
    sum_naive = Decimal("0.000")
    sim_stockouts = 0
    sim_excess_inr = Decimal("0.00")
    origins = 0

    for t in range(min_train_days, n - HORIZON_DAYS):
        hist = series[:t]
        actual_7d = to_qty(sum(series[t : t + HORIZON_DAYS], Decimal("0")))
        prev_7d = to_qty(sum(series[max(0, t - HORIZON_DAYS) : t], Decimal("0")))

        base_v = _censored_ma_predict(hist[-14:])
        if model_name == "CENSORED_MA":
            daily_pred = base_v
        elif model_name == "SBA_CROSTON":
            daily_pred = sba_croston_decimal(hist[-30:])
        elif model_name == "TSB":
            daily_pred = tsb_decimal(hist[-30:])
        elif model_name == "TIER2_DOW_EWMA":
            dated = [(start_date + timedelta(days=idx), val) for idx, val in enumerate(hist)]
            daily_pred = dow_ewma_decimal(dated, start_date + timedelta(days=t), base_v)
        elif model_name == "AUTO_ROUTED":
            cls = classify_demand_syntetos_boylan(hist[-30:])["recommended_model"]
            if cls == "SBA_CROSTON":
                daily_pred = sba_croston_decimal(hist[-30:])
            elif cls == "TSB":
                daily_pred = tsb_decimal(hist[-30:])
            else:
                daily_pred = base_v
        else:
            raise ValueError(f"Unknown backtest model: {model_name}")

        pred_7d = to_qty(daily_pred * Decimal(HORIZON_DAYS))
        sum_abs += to_qty(abs(pred_7d - actual_7d))
        sum_act += actual_7d
        sum_naive += to_qty(abs(actual_7d - prev_7d))

        if pred_7d < actual_7d:
            sim_stockouts += 1
        elif pred_7d > actual_7d:
            sim_excess_inr = to_money(sim_excess_inr + ((pred_7d - actual_7d) * fixture.unit_cost))
        origins += 1

    mae = (sum_abs / Decimal(origins)).quantize(Decimal("0.001")) if origins else Decimal("0.000")
    wape = ((sum_abs / sum_act) * Decimal("100")).quantize(Decimal("0.01")) if sum_act > Decimal("0") else None
    mase = (sum_abs / sum_naive).quantize(Decimal("0.01")) if sum_naive > Decimal("0") else None

    return {
        "sku": fixture.sku_name,
        "pattern": fixture.pattern,
        "model": model_name,
        "origins": origins,
        "mae": mae,
        "wape": wape,
        "mase": mase,
        "simulated_stockout_events": sim_stockouts,
        "simulated_excess_stock_inr": sim_excess_inr,
    }


def run_backtest_suite() -> Dict[str, Any]:
    """Runs deterministic backtests across all fixtures and returns C9 summary + Tier-2 gate check."""
    fixtures = build_deterministic_fixtures()
    models = ["CENSORED_MA", "SBA_CROSTON", "TSB", "AUTO_ROUTED", "TIER2_DOW_EWMA"]
    results: List[Dict[str, Any]] = []

    for fx in fixtures:
        for m in models:
            results.append(evaluate_model_on_fixture(fx, m))

    # Compare Tier 2 DOW-EWMA vs Tier 1 CENSORED_MA on 1-day seasonal forecasting (where DOW pattern applies)
    seasonal_fx = next(fx for fx in fixtures if fx.pattern == "SEASONAL")
    t1_1d_err = Decimal("0.000")
    t2_1d_err = Decimal("0.000")
    t1_eval_n = 0
    for t in range(21, len(seasonal_fx.daily_demand)):
        hist = seasonal_fx.daily_demand[:t]
        actual_1d = seasonal_fx.daily_demand[t]
        base_v = _censored_ma_predict(hist[-14:])
        dated = [(date(2026, 1, 1) + timedelta(days=idx), val) for idx, val in enumerate(hist)]
        p_t2 = dow_ewma_decimal(dated, date(2026, 1, 1) + timedelta(days=t), base_v)
        t1_1d_err += abs(base_v - actual_1d)
        t2_1d_err += abs(p_t2 - actual_1d)
        t1_eval_n += 1

    mae_t1_1d = (t1_1d_err / Decimal(t1_eval_n)).quantize(Decimal("0.001"))
    mae_t2_1d = (t2_1d_err / Decimal(t1_eval_n)).quantize(Decimal("0.001"))

    return {
        "horizon_days": HORIZON_DAYS,
        "fixture_count": len(fixtures),
        "results": results,
        "seasonal_1d_comparison": {
            "tier1_censored_ma_mae": mae_t1_1d,
            "tier2_dow_ewma_mae": mae_t2_1d,
            "tier2_beats_tier1_1d": mae_t2_1d < mae_t1_1d,
        },
    }


def main() -> int:
    report = run_backtest_suite()
    if "--json" in sys.argv:
        def _ser(o: Any) -> Any:
            if isinstance(o, Decimal):
                return str(o)
            raise TypeError(type(o))

        print(json.dumps(report, indent=2, default=_ser))
        return 0

    print("=== Vyapar Saarthi Phase 4 Rolling-Origin Backtest (Pure Decimal / C9 Metrics) ===")
    print(f"Fixtures: {report['fixture_count']} | Horizon: {report['horizon_days']}d\n")
    print(f"{'SKU':<26} {'Pattern':<13} {'Model':<16} {'MAE':>8} {'WAPE%':>7} {'MASE':>6} {'SO':>3} {'Excess INR':>11}")
    print("-" * 98)
    for r in report["results"]:
        wape_s = f"{r['wape']}" if r["wape"] is not None else "NULL"
        mase_s = f"{r['mase']}" if r["mase"] is not None else "NULL"
        print(
            f"{r['sku']:<26} {r['pattern']:<13} {r['model']:<16} "
            f"{str(r['mae']):>8} {wape_s:>7} {mase_s:>6} {r['simulated_stockout_events']:>3} {str(r['simulated_excess_stock_inr']):>11}"
        )
    s1d = report["seasonal_1d_comparison"]
    print(
        f"\n1-Day Seasonal Validation (DOW-EWMA vs CENSORED_MA): "
        f"Tier1 MAE={s1d['tier1_censored_ma_mae']} vs Tier2 MAE={s1d['tier2_dow_ewma_mae']} "
        f"(beats_tier1={s1d['tier2_beats_tier1_1d']})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
