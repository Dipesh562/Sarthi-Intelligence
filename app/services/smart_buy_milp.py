from __future__ import annotations

from decimal import Decimal
from typing import Any, Dict, List

from app.services.smart_buy_engine import (
    _ceil_to_pack,
    _supplier_key,
    select_best_supplier_offer,
    solve_smart_buy_greedy,
)
from app.utils.decimal_math import to_money, to_qty


class SolverUnavailableError(RuntimeError):
    """Raised when scipy/HiGHS is not installed in the Python environment."""


def _to_paise(amount: Decimal) -> int:
    return int((to_money(amount) * Decimal("100")).to_integral_value())


def solve_smart_buy_milp(
    skus: List[Dict[str, Any]],
    budget_inr: Decimal,
    *,
    include_unlinked_skus: bool = True,
) -> Dict[str, Any]:
    """
    X6 Prototype Solver: Integer-paise MILP (`scipy.optimize.milp` / HiGHS)
    optimizing urgent coverage subject to supplier MOQ, pack multiples,
    min_order_value_inr, delivery_fee_inr, and strict budget_inr ceiling.
    Always runs a final Decimal post-check before returning.
    """
    try:
        import numpy as np
        from scipy.optimize import Bounds, LinearConstraint, milp
    except ImportError as exc:
        raise SolverUnavailableError("scipy is unavailable in the current Python runtime.") from exc

    budget = max(Decimal("0.00"), to_money(budget_inr))
    budget_paise = _to_paise(budget)

    # Delegate initial classification & candidate preparation to greedy baseline logic
    greedy_base = solve_smart_buy_greedy(skus, budget, include_unlinked_skus=include_unlinked_skus)

    # Reconstruct candidate offers cleanly for MILP comparison
    opt_items: List[Dict[str, Any]] = []
    supplier_meta: Dict[str, Dict[str, Any]] = {}
    for sku in skus:
        vel = max(Decimal("0.0000"), Decimal(str(sku.get("censored_daily_velocity", "0") or "0")))
        days_rem = Decimal(str(sku.get("days_until_stockout", "999.00") or "999.00"))
        if vel <= Decimal("0.0000") or days_rem > Decimal("14.00"):
            continue
        best = select_best_supplier_offer(sku, list(sku.get("offers") or []), include_unlinked_skus=include_unlinked_skus)
        if not best:
            continue
        curr = to_qty(sku.get("current_stock", "0.000"))
        inc = to_qty(sku.get("incoming_po_qty", "0.000"))
        raw_t = max(Decimal("0.000"), to_qty(vel * (Decimal(best["lead_time_days"]) + Decimal("7")) * Decimal("1.25") - (curr + inc)))
        full_q = _ceil_to_pack(raw_t, best["moq_qty"], best["pack_size_multiple"])
        if full_q <= Decimal("0.000"):
            continue
        min_q = min(full_q, best["moq_qty"])
        max_packs = max(1, int((full_q / best["pack_size_multiple"]).to_integral_value()))
        sk = _supplier_key(best["supplier_id"])
        supplier_meta[sk] = best
        opt_items.append(
            {
                "sku": sku,
                "offer": best,
                "supplier_key": sk,
                "min_q": min_q,
                "pack": best["pack_size_multiple"],
                "max_packs": max_packs,
                "urgency_weight": max(1, int((Decimal("30.00") - min(days_rem, Decimal("29.00"))) * Decimal("10"))),
            }
        )

    if not opt_items:
        greedy_base["solver_used"] = "milp"
        return greedy_base

    # Decision variables:
    #   For each item i: y_i in {0,1} (buy item), extra_packs p_i >= 0 integer
    #   For each supplier s: z_s in {0,1} (activate supplier -> delivery fee + MOV)
    n_items = len(opt_items)
    sup_keys = sorted(supplier_meta.keys())
    sup_idx = {k: i for i, k in enumerate(sup_keys)}
    n_sups = len(sup_keys)
    n_vars = 2 * n_items + n_sups

    c = np.zeros(n_vars)
    integrality = np.ones(n_vars)
    lb = np.zeros(n_vars)
    ub = np.ones(n_vars)

    for i, it in enumerate(opt_items):
        # Negative reward (minimization) proportional to urgency * qty
        c[i] = -float(it["urgency_weight"]) * float(it["min_q"])
        c[n_items + i] = -float(it["urgency_weight"]) * float(it["pack"]) * 0.5
        ub[n_items + i] = max(0, it["max_packs"] - 1)

    for s_idx, sk in enumerate(sup_keys):
        c[2 * n_items + s_idx] = float(_to_paise(supplier_meta[sk]["delivery_fee_inr"])) * 0.001

    rows = []
    row_lb = []
    row_ub = []

    # 1. Total paise <= budget_paise
    b_row = np.zeros(n_vars)
    for i, it in enumerate(opt_items):
        unit_p = _to_paise(it["offer"]["quoted_unit_cost"])
        b_row[i] = int(it["min_q"] * unit_p)
        b_row[n_items + i] = int(it["pack"] * unit_p)
    for s_idx, sk in enumerate(sup_keys):
        b_row[2 * n_items + s_idx] = _to_paise(supplier_meta[sk]["delivery_fee_inr"])
    rows.append(b_row)
    row_lb.append(-np.inf)
    row_ub.append(budget_paise)

    # 2. Extra packs only allowed if item selected: p_i - M*y_i <= 0
    for i, it in enumerate(opt_items):
        r = np.zeros(n_vars)
        r[n_items + i] = 1
        r[i] = -max(1, it["max_packs"])
        rows.append(r)
        row_lb.append(-np.inf)
        row_ub.append(0)

    # 3. Item forces supplier active: y_i - z_s <= 0
    for i, it in enumerate(opt_items):
        r = np.zeros(n_vars)
        r[i] = 1
        r[2 * n_items + sup_idx[it["supplier_key"]]] = -1
        rows.append(r)
        row_lb.append(-np.inf)
        row_ub.append(0)

    # 4. Supplier MOV: sum(item_paise in s) - MOV_paise * z_s >= 0
    for s_idx, sk in enumerate(sup_keys):
        mov_p = _to_paise(supplier_meta[sk]["min_order_value_inr"])
        if mov_p > 0:
            r = np.zeros(n_vars)
            for i, it in enumerate(opt_items):
                if it["supplier_key"] == sk:
                    unit_p = _to_paise(it["offer"]["quoted_unit_cost"])
                    r[i] = int(it["min_q"] * unit_p)
                    r[n_items + i] = int(it["pack"] * unit_p)
            r[2 * n_items + s_idx] = -mov_p
            rows.append(r)
            row_lb.append(0)
            row_ub.append(np.inf)

    res = milp(
        c=c,
        integrality=integrality,
        bounds=Bounds(lb, ub),
        constraints=LinearConstraint(np.array(rows), row_lb, row_ub),
    )
    if not res.success or res.x is None:
        return greedy_base

    x = np.rint(res.x).astype(int)
    buy_now: List[Dict[str, Any]] = []
    supplier_groups: Dict[str, Dict[str, Any]] = {}
    for i, it in enumerate(opt_items):
        if x[i] <= 0:
            continue
        off = it["offer"]
        qty = to_qty(it["min_q"] + (Decimal(int(x[n_items + i])) * it["pack"]))
        line_total = to_money(qty * off["quoted_unit_cost"])
        buy_now.append(
            {
                "product_id": it["sku"]["product_id"],
                "product_name": it["sku"]["product_name"],
                "unit": it["sku"].get("unit", "unit"),
                "band": "MILP_SELECTED",
                "recommended_qty": qty,
                "quoted_unit_cost": off["quoted_unit_cost"],
                "line_total_inr": line_total,
                "supplier_id": off["supplier_id"],
                "supplier_name": off["supplier_name"],
                "lead_time_days": off["lead_time_days"],
                "moq_qty": off["moq_qty"],
                "pack_size_multiple": off["pack_size_multiple"],
                "unassigned_supplier": off["unassigned_supplier"],
                "reason": f"MILP optimal lot: qty {qty}, cost INR {line_total}.",
            }
        )
        sk = it["supplier_key"]
        grp = supplier_groups.setdefault(
            sk,
            {
                "supplier_id": off["supplier_id"],
                "supplier_name": off["supplier_name"],
                "phone_whatsapp": off["phone_whatsapp"],
                "items_subtotal_inr": Decimal("0.00"),
                "delivery_fee_inr": off["delivery_fee_inr"],
                "min_order_value_inr": off["min_order_value_inr"],
                "total_with_delivery_inr": Decimal("0.00"),
                "item_count": 0,
            },
        )
        grp["items_subtotal_inr"] = to_money(grp["items_subtotal_inr"] + line_total)
        grp["total_with_delivery_inr"] = to_money(grp["items_subtotal_inr"] + grp["delivery_fee_inr"])
        grp["item_count"] += 1

    # Mandatory Decimal post-check (R-1 / X6): fall back to greedy if rounding ever exceeds budget
    total_dec = to_money(sum((g["total_with_delivery_inr"] for g in supplier_groups.values()), Decimal("0.00")))
    if total_dec > budget:
        return greedy_base

    greedy_base["buy_now_items"] = buy_now
    greedy_base["supplier_breakdown"] = list(supplier_groups.values())
    greedy_base["recommended_spend_inr"] = total_dec
    greedy_base["solver_used"] = "milp"
    return greedy_base
