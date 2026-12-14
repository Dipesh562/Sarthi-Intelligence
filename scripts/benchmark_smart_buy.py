#!/usr/bin/env python3
"""
X6 Solver Benchmark Harness (Phase 6 / P6-3):
Benchmarks the Two-Pass Priority-Knapsack Greedy oracle vs scipy.optimize.milp (if installed)
across a deterministic 20-store kirana fixture suite (MOQs, pack multiples, supplier MOV, delivery fees).
Never fabricates MILP metrics if scipy is absent on Python 3.14.

Usage:
    python scripts/benchmark_smart_buy.py [--json]
"""

from __future__ import annotations

import json
import os
import sys
import time
from decimal import Decimal
from typing import Any, Dict, List

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.services.smart_buy_engine import solve_smart_buy_greedy
from app.services.smart_buy_milp import SolverUnavailableError, solve_smart_buy_milp


def build_20_store_fixtures() -> List[Dict[str, Any]]:
    fixtures: List[Dict[str, Any]] = []
    for s in range(1, 21):
        budget = Decimal(str(5000 + (s * 600)))
        skus = [
            {
                "product_id": s * 100 + 1,
                "product_name": f"Atta 5kg S{s}",
                "unit": "bag",
                "current_stock": Decimal("3.000"),
                "incoming_po_qty": Decimal("0.000"),
                "censored_daily_velocity": Decimal("4.0000"),
                "days_until_stockout": Decimal("0.75"),
                "unit_cost": Decimal("220.00"),
                "selling_price": Decimal("250.00"),
                "offers": [
                    {
                        "supplier_id": s * 10 + 1,
                        "supplier_name": f"Fast Wholesaler {s}",
                        "quoted_unit_cost": Decimal("225.00"),
                        "moq_qty": Decimal("5.000"),
                        "pack_size_multiple": Decimal("5.000"),
                        "lead_time_days": 1,
                        "min_order_value_inr": Decimal("1000.00"),
                        "delivery_fee_inr": Decimal("50.00"),
                        "composite_reliability_score": Decimal("94.00"),
                    },
                    {
                        "supplier_id": s * 10 + 2,
                        "supplier_name": f"Slow Cheap Depot {s}",
                        "quoted_unit_cost": Decimal("210.00"),
                        "moq_qty": Decimal("10.000"),
                        "pack_size_multiple": Decimal("5.000"),
                        "lead_time_days": 5,
                        "min_order_value_inr": Decimal("2000.00"),
                        "delivery_fee_inr": Decimal("0.00"),
                        "composite_reliability_score": Decimal("72.00"),
                    },
                ],
            },
            {
                "product_id": s * 100 + 2,
                "product_name": f"Cooking Oil 1L S{s}",
                "unit": "pouch",
                "current_stock": Decimal("6.000"),
                "incoming_po_qty": Decimal("0.000"),
                "censored_daily_velocity": Decimal("3.0000"),
                "days_until_stockout": Decimal("2.00"),
                "unit_cost": Decimal("118.00"),
                "selling_price": Decimal("135.00"),
                "offers": [
                    {
                        "supplier_id": s * 10 + 1,
                        "supplier_name": f"Fast Wholesaler {s}",
                        "quoted_unit_cost": Decimal("118.00"),
                        "moq_qty": Decimal("6.000"),
                        "pack_size_multiple": Decimal("6.000"),
                        "lead_time_days": 1,
                        "min_order_value_inr": Decimal("1000.00"),
                        "delivery_fee_inr": Decimal("50.00"),
                        "composite_reliability_score": Decimal("94.00"),
                    }
                ],
            },
            {
                "product_id": s * 100 + 3,
                "product_name": f"Dal 1kg S{s}",
                "unit": "kg",
                "current_stock": Decimal("12.000"),
                "incoming_po_qty": Decimal("0.000"),
                "censored_daily_velocity": Decimal("1.5000"),
                "days_until_stockout": Decimal("8.00"),
                "unit_cost": Decimal("110.00"),
                "selling_price": Decimal("130.00"),
                "offers": [],
            },
            {
                "product_id": s * 100 + 4,
                "product_name": f"Overstock Biscuit S{s}",
                "unit": "pack",
                "current_stock": Decimal("40.000"),
                "incoming_po_qty": Decimal("0.000"),
                "censored_daily_velocity": Decimal("0.5000"),
                "days_until_stockout": Decimal("80.00"),
                "unit_cost": Decimal("25.00"),
                "selling_price": Decimal("30.00"),
                "offers": [],
            },
        ]
        fixtures.append({"store_idx": s, "budget_inr": budget, "skus": skus})
    return fixtures


def run_benchmark() -> Dict[str, Any]:
    fixtures = build_20_store_fixtures()
    greedy_times_ms: List[float] = []
    milp_times_ms: List[float] = []
    greedy_utilizations: List[Decimal] = []
    milp_available = True
    invariant_failures = 0

    for fx in fixtures:
        t0 = time.perf_counter()
        g_res = solve_smart_buy_greedy(fx["skus"], fx["budget_inr"])
        greedy_times_ms.append((time.perf_counter() - t0) * 1000.0)
        if g_res["recommended_spend_inr"] > fx["budget_inr"]:
            invariant_failures += 1
        greedy_utilizations.append(g_res["recommended_spend_inr"] / fx["budget_inr"])

        if milp_available:
            try:
                t1 = time.perf_counter()
                m_res = solve_smart_buy_milp(fx["skus"], fx["budget_inr"])
                milp_times_ms.append((time.perf_counter() - t1) * 1000.0)
                if m_res["recommended_spend_inr"] > fx["budget_inr"]:
                    invariant_failures += 1
            except SolverUnavailableError:
                milp_available = False

    avg_util = (sum(greedy_utilizations, Decimal("0")) / Decimal(len(greedy_utilizations)) * Decimal("100")).quantize(Decimal("0.01"))
    return {
        "fixture_stores": len(fixtures),
        "budget_invariant_failures": invariant_failures,
        "greedy_max_ms": round(max(greedy_times_ms), 2),
        "greedy_avg_util_pct": str(avg_util),
        "milp_available": milp_available,
        "milp_max_ms": round(max(milp_times_ms), 2) if milp_times_ms else None,
        "decision": "KEEP_GREEDY_ORACLE" if not milp_available else "MILP_BENCHMARKED",
    }


def main() -> int:
    rep = run_benchmark()
    if "--json" in sys.argv:
        print(json.dumps(rep, indent=2))
    else:
        print("=== X6 Smart Buy Solver Benchmark (20-Store Fixture Suite) ===")
        for k, v in rep.items():
            print(f"{k}: {v}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
