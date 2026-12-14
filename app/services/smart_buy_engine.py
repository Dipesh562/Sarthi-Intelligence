from __future__ import annotations

from datetime import date, datetime
from decimal import ROUND_CEILING, Decimal
from typing import Any, Dict, List, Optional

from config import Config
from app.constants.stock_bands import (
    DEAD_STOCK_MIN_CAPITAL_INR,
    DEFAULT_COVERAGE_DAYS,
    DEFAULT_LEAD_TIME_DAYS,
    SAFETY_STOCK_MULTIPLIER,
    STOCK_BAND_CRITICAL,
    STOCK_BAND_DEAD_STOCK_AVOID,
    STOCK_BAND_NORMAL,
    STOCK_BAND_POSTPONED,
    STOCK_BAND_URGENT,
    classify_stock_band,
)
from app.models import Product, Supplier, SupplierProduct
from app.services.forecast_engine import compute_store_forecasts
from app.utils.decimal_math import to_money, to_qty


def _ceil_to_pack(raw_qty: Decimal, moq: Decimal, pack: Decimal) -> Decimal:
    if raw_qty <= Decimal("0.000"):
        return Decimal("0.000")
    packs = (raw_qty / pack).to_integral_value(rounding=ROUND_CEILING)
    return to_qty(max(moq, packs * pack))


def select_best_supplier_offer(
    sku: Dict[str, Any],
    offers: List[Dict[str, Any]],
    *,
    include_unlinked_skus: bool = True,
) -> Optional[Dict[str, Any]]:
    """
    Ranks supplier quotes balancing unit cost, stockout-delay penalty, and reliability penalty:
      EffectiveCost = (target_qty * unit_cost) + StockoutPenalty(L, days_rem) + ReliabilityPenalty(R)
    Fast reliable suppliers beat slightly cheaper slow suppliers when stockout is imminent.
    """
    velocity = max(Decimal("0.0000"), Decimal(str(sku.get("censored_daily_velocity", "0"))))
    days_rem = Decimal(str(sku.get("days_until_stockout", "999.00")))
    sell_price = to_money(sku.get("selling_price", sku.get("unit_cost", "0.00")))

    if not offers:
        if not include_unlinked_skus:
            return None
        fallback_cost = to_money(sku.get("unit_cost", "0.00"))
        if fallback_cost <= Decimal("0.00"):
            fallback_cost = max(Decimal("1.00"), sell_price)
        return {
            "supplier_id": None,
            "supplier_name": "UNASSIGNED_SUPPLIER",
            "phone_whatsapp": None,
            "quoted_unit_cost": fallback_cost,
            "moq_qty": Decimal("1.000"),
            "pack_size_multiple": Decimal("1.000"),
            "lead_time_days": int(DEFAULT_LEAD_TIME_DAYS),
            "min_order_value_inr": Decimal("0.00"),
            "delivery_fee_inr": Decimal("0.00"),
            "composite_reliability_score": Decimal("88.00"),
            "unassigned_supplier": True,
        }

    scored: List[tuple[Decimal, Dict[str, Any]]] = []
    for off in offers:
        lead = max(0, int(off.get("lead_time_days", 2)))
        unit_cost = to_money(off["quoted_unit_cost"])
        moq = max(Decimal("0.001"), to_qty(off.get("moq_qty", "1.000")))
        pack = max(Decimal("0.001"), to_qty(off.get("pack_size_multiple", "1.000")))
        rel = to_money(off.get("composite_reliability_score", "88.00"))

        raw_target = max(
            moq,
            velocity * (Decimal(lead) + DEFAULT_COVERAGE_DAYS) * SAFETY_STOCK_MULTIPLIER
            - to_qty(sku.get("current_stock", "0.000"))
            - to_qty(sku.get("incoming_po_qty", "0.000")),
        )
        lot_qty = _ceil_to_pack(raw_target, moq, pack)
        base_spend = to_money(lot_qty * unit_cost)

        # Stockout penalty when supplier takes longer than remaining days of cover
        excess_wait = max(Decimal("0.00"), Decimal(lead) - days_rem)
        stockout_penalty = to_money(excess_wait * velocity * max(unit_cost, sell_price) * Decimal("2.00"))

        # Reliability penalty: lower score increases effective cost
        rel_gap = max(Decimal("0.00"), (Decimal("100.00") - rel) / Decimal("100.00"))
        rel_penalty = to_money(base_spend * rel_gap * Decimal("0.25"))

        effective = to_money(base_spend + stockout_penalty + rel_penalty)
        normalized_offer = {
            "supplier_id": off["supplier_id"],
            "supplier_name": off.get("supplier_name") or f"Supplier #{off['supplier_id']}",
            "phone_whatsapp": off.get("phone_whatsapp"),
            "quoted_unit_cost": unit_cost,
            "moq_qty": moq,
            "pack_size_multiple": pack,
            "lead_time_days": lead,
            "min_order_value_inr": to_money(off.get("min_order_value_inr", "0.00")),
            "delivery_fee_inr": to_money(off.get("delivery_fee_inr", "0.00")),
            "composite_reliability_score": rel,
            "unassigned_supplier": False,
        }
        scored.append((effective, normalized_offer))

    scored.sort(key=lambda pair: (pair[0], pair[1]["lead_time_days"], pair[1]["quoted_unit_cost"]))
    return scored[0][1]


def _supplier_key(sup_id: Optional[int]) -> str:
    return f"SUP_{sup_id}" if sup_id is not None else "UNASSIGNED"


def solve_smart_buy_greedy(
    skus: List[Dict[str, Any]],
    budget_inr: Decimal,
    *,
    include_unlinked_skus: bool = True,
) -> Dict[str, Any]:
    """
    Two-Pass Constrained Priority-Knapsack baseline & correctness oracle in pure Decimal:
      - Pass 1: Minimum viable urgent lot for CRITICAL/URGENT SKUs (days <= L + 3).
      - Pass 2: Expand active & normal items to 7d+ safety target; top up suppliers below MOV if affordable.
      - Enforces supplier MOV + delivery fee and hard-verifies Decimal spend <= budget_inr.
    """
    budget = max(Decimal("0.00"), to_money(budget_inr))

    avoid_items: List[Dict[str, Any]] = []
    postponed_items: List[Dict[str, Any]] = []
    candidates: List[Dict[str, Any]] = []
    capital_saved = Decimal("0.00")

    for sku in skus:
        curr_stock = to_qty(sku.get("current_stock", "0.000"))
        incoming = to_qty(sku.get("incoming_po_qty", "0.000"))
        vel = max(Decimal("0.0000"), Decimal(str(sku.get("censored_daily_velocity", "0") or "0")))
        days_rem = Decimal(str(sku.get("days_until_stockout", "999.00") or "999.00"))
        unit_cost = to_money(sku.get("unit_cost", "0.00"))
        trapped_cap = to_money(curr_stock * unit_cost)

        offers = list(sku.get("offers") or [])
        best = select_best_supplier_offer(sku, offers, include_unlinked_skus=include_unlinked_skus)
        lead_days = Decimal(best["lead_time_days"]) if best else DEFAULT_LEAD_TIME_DAYS

        band = classify_stock_band(days_rem, trapped_cap, lead_time_days=lead_days)

        if band == STOCK_BAND_DEAD_STOCK_AVOID and trapped_cap >= DEAD_STOCK_MIN_CAPITAL_INR:
            capital_saved = to_money(capital_saved + trapped_cap)
            avoid_items.append(
                {
                    "product_id": sku["product_id"],
                    "product_name": sku["product_name"],
                    "unit": sku.get("unit", "unit"),
                    "band": band,
                    "current_stock": curr_stock,
                    "days_until_stockout": days_rem,
                    "avoided_spend_inr": trapped_cap,
                    "reason": f"Overstocked ({days_rem} days cover, INR {trapped_cap} trapped). Do not reorder.",
                }
            )
            continue

        if band == STOCK_BAND_POSTPONED or vel <= Decimal("0.0000") or best is None:
            reason = "Healthy buffer (14-30d+ cover)" if band == STOCK_BAND_POSTPONED else "No active supplier/demand"
            postponed_items.append(
                {
                    "product_id": sku["product_id"],
                    "product_name": sku["product_name"],
                    "unit": sku.get("unit", "unit"),
                    "band": band,
                    "current_stock": curr_stock,
                    "days_until_stockout": days_rem,
                    "reason": reason,
                }
            )
            continue

        target_raw = max(
            Decimal("0.000"),
            to_qty((vel * (Decimal(best["lead_time_days"]) + DEFAULT_COVERAGE_DAYS) * SAFETY_STOCK_MULTIPLIER) - (curr_stock + incoming)),
        )
        full_qty = _ceil_to_pack(target_raw, best["moq_qty"], best["pack_size_multiple"])
        if full_qty <= Decimal("0.000"):
            postponed_items.append(
                {
                    "product_id": sku["product_id"],
                    "product_name": sku["product_name"],
                    "unit": sku.get("unit", "unit"),
                    "band": band,
                    "current_stock": curr_stock,
                    "days_until_stockout": days_rem,
                    "reason": "Stock + incoming already covers target buffer.",
                }
            )
            continue

        # Minimum viable urgent lot: cover lead time + 2 days
        min_cover_raw = max(
            best["moq_qty"],
            to_qty((vel * (Decimal(best["lead_time_days"]) + Decimal("2.00"))) - (curr_stock + incoming)),
        )
        min_qty = min(full_qty, _ceil_to_pack(min_cover_raw, best["moq_qty"], best["pack_size_multiple"]))

        candidates.append(
            {
                "product_id": sku["product_id"],
                "product_name": sku["product_name"],
                "unit": sku.get("unit", "unit"),
                "band": band,
                "current_stock": curr_stock,
                "days_until_stockout": days_rem,
                "censored_daily_velocity": vel,
                "offer": best,
                "min_qty": min_qty,
                "full_qty": full_qty,
                "chosen_qty": Decimal("0.000"),
            }
        )

    band_prio = {STOCK_BAND_CRITICAL: 0, STOCK_BAND_URGENT: 1, STOCK_BAND_NORMAL: 2}
    candidates.sort(key=lambda c: (band_prio.get(c["band"], 9), c["days_until_stockout"], c["offer"]["quoted_unit_cost"] * c["min_qty"]))

    active_suppliers: Dict[str, Decimal] = {}  # sup_key -> current item spend

    def _current_total_spend() -> Decimal:
        items_tot = Decimal("0.00")
        fees_tot = Decimal("0.00")
        seen_sup = set()
        for c in candidates:
            if c["chosen_qty"] > Decimal("0.000"):
                off = c["offer"]
                items_tot = to_money(items_tot + to_money(c["chosen_qty"] * off["quoted_unit_cost"]))
                sk = _supplier_key(off["supplier_id"])
                if sk not in seen_sup:
                    seen_sup.add(sk)
                    fees_tot = to_money(fees_tot + off["delivery_fee_inr"])
        return to_money(items_tot + fees_tot)

    # Pass 1: Allocate minimum viable lots for urgent/critical SKUs within budget
    for c in candidates:
        off = c["offer"]
        sk = _supplier_key(off["supplier_id"])
        delta_items = to_money(c["min_qty"] * off["quoted_unit_cost"])
        fee_needed = off["delivery_fee_inr"] if sk not in active_suppliers else Decimal("0.00")
        if _current_total_spend() + delta_items + fee_needed <= budget:
            c["chosen_qty"] = c["min_qty"]
            active_suppliers[sk] = to_money(active_suppliers.get(sk, Decimal("0.00")) + delta_items)

    # Pass 2: Top up remaining coverage to full target in pack increments (prioritizing MOV shortfalls first)
    for _pass in (0, 1):
        # First pass focuses on suppliers currently below min_order_value_inr; second expands all
        for c in candidates:
            off = c["offer"]
            sk = _supplier_key(off["supplier_id"])
            if _pass == 0:
                if sk not in active_suppliers or active_suppliers[sk] >= off["min_order_value_inr"]:
                    continue
            while c["chosen_qty"] < c["full_qty"]:
                next_step = off["moq_qty"] if c["chosen_qty"] == Decimal("0.000") else off["pack_size_multiple"]
                target_next = min(c["full_qty"], to_qty(c["chosen_qty"] + next_step))
                add_qty = to_qty(target_next - c["chosen_qty"])
                if add_qty <= Decimal("0.000"):
                    break
                delta_cost = to_money(add_qty * off["quoted_unit_cost"])
                fee_needed = off["delivery_fee_inr"] if sk not in active_suppliers else Decimal("0.00")
                if _current_total_spend() + delta_cost + fee_needed <= budget:
                    c["chosen_qty"] = target_next
                    active_suppliers[sk] = to_money(active_suppliers.get(sk, Decimal("0.00")) + delta_cost)
                else:
                    break

    # Enforce supplier min_order_value_inr: drop suppliers unable to meet MOV within budget
    for sk, sup_subtotal in list(active_suppliers.items()):
        sample = next((c["offer"] for c in candidates if _supplier_key(c["offer"]["supplier_id"]) == sk and c["chosen_qty"] > Decimal("0.000")), None)
        if sample and sup_subtotal < sample["min_order_value_inr"]:
            for c in candidates:
                if _supplier_key(c["offer"]["supplier_id"]) == sk and c["chosen_qty"] > Decimal("0.000"):
                    c["chosen_qty"] = Decimal("0.000")
                    c["drop_reason"] = (
                        f"Supplier minimum order value INR {sample['min_order_value_inr']} "
                        f"not met within remaining budget."
                    )

    buy_now_items: List[Dict[str, Any]] = []
    supplier_groups: Dict[str, Dict[str, Any]] = {}

    for c in candidates:
        off = c["offer"]
        if c["chosen_qty"] > Decimal("0.000"):
            line_total = to_money(c["chosen_qty"] * off["quoted_unit_cost"])
            buy_now_items.append(
                {
                    "product_id": c["product_id"],
                    "product_name": c["product_name"],
                    "unit": c["unit"],
                    "band": c["band"],
                    "recommended_qty": c["chosen_qty"],
                    "quoted_unit_cost": off["quoted_unit_cost"],
                    "line_total_inr": line_total,
                    "supplier_id": off["supplier_id"],
                    "supplier_name": off["supplier_name"],
                    "lead_time_days": off["lead_time_days"],
                    "moq_qty": off["moq_qty"],
                    "pack_size_multiple": off["pack_size_multiple"],
                    "unassigned_supplier": off["unassigned_supplier"],
                    "reason": f"{c['band']}: {c['days_until_stockout']}d cover; MOQ {off['moq_qty']}, cost INR {line_total}.",
                }
            )
            sk = _supplier_key(off["supplier_id"])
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
        else:
            moq_cost = to_money(c["min_qty"] * off["quoted_unit_cost"] + off["delivery_fee_inr"])
            reason = c.get("drop_reason") or f"Insufficient budget for min lot ({c['min_qty']} {c['unit']}, cost INR {moq_cost})."
            postponed_items.append(
                {
                    "product_id": c["product_id"],
                    "product_name": c["product_name"],
                    "unit": c["unit"],
                    "band": c["band"],
                    "current_stock": c["current_stock"],
                    "days_until_stockout": c["days_until_stockout"],
                    "moq_cost_inr": moq_cost,
                    "reason": reason,
                }
            )

    recommended_spend = to_money(sum((g["total_with_delivery_inr"] for g in supplier_groups.values()), Decimal("0.00")))
    if recommended_spend > budget:
        raise AssertionError(f"Budget invariant violated: spend={recommended_spend} > budget={budget}")

    summary = (
        f"Planned {len(buy_now_items)} urgent/normal buys for INR {recommended_spend} "
        f"(within INR {budget} budget); paused {len(avoid_items)} slow items saving INR {capital_saved}."
    )
    return {
        "budget_inr": budget,
        "recommended_spend_inr": recommended_spend,
        "buy_now_items": buy_now_items,
        "postponed_items": postponed_items,
        "avoid_buying_items": avoid_items,
        "supplier_breakdown": list(supplier_groups.values()),
        "capital_saved_inr": capital_saved,
        "summary_explanation": summary,
        "solver_used": "greedy",
    }


def compute_store_smart_buy(
    store_id: int,
    budget_inr: Decimal,
    *,
    include_unlinked_skus: bool = True,
    as_of_date: Optional[date] = None,
    solver_mode: Optional[str] = None,
) -> Dict[str, Any]:
    """Builds SKU & supplier state from DB for `store_id` and runs greedy or MILP solver."""
    fc = compute_store_forecasts(store_id, as_of_date=as_of_date, persist_states=False, log_horizon=False)
    products = {
        p.product_id: p
        for p in Product.query.filter_by(store_id=store_id, is_active=True).all()
    }
    sup_links = SupplierProduct.query.filter_by(store_id=store_id).all()
    offers_by_pid: Dict[int, List[Dict[str, Any]]] = {}
    for link in sup_links:
        sup = Supplier.query.filter_by(store_id=store_id, id=link.supplier_id, is_active=True).first()
        if not sup:
            continue
        offers_by_pid.setdefault(link.product_id, []).append(
            {
                "supplier_id": sup.id,
                "supplier_name": sup.name,
                "phone_whatsapp": sup.phone_whatsapp,
                "quoted_unit_cost": to_money(link.quoted_unit_cost),
                "moq_qty": to_qty(link.moq_qty),
                "pack_size_multiple": to_qty(link.pack_size_multiple),
                "lead_time_days": int(link.lead_time_days),
                "min_order_value_inr": to_money(sup.min_order_value_inr),
                "delivery_fee_inr": to_money(sup.delivery_fee_inr),
                "composite_reliability_score": to_money(sup.composite_reliability_score),
            }
        )

    sku_inputs: List[Dict[str, Any]] = []
    for item in fc["items"]:
        pid = item["product_id"]
        prod = products.get(pid)
        if not prod:
            continue
        sku_inputs.append(
            {
                "product_id": pid,
                "product_name": prod.name,
                "unit": prod.unit,
                "current_stock": to_qty(item["current_stock"]),
                "incoming_po_qty": to_qty(item["incoming_po_qty"]),
                "censored_daily_velocity": item["censored_velocity"] or Decimal("0.0000"),
                "days_until_stockout": item["days_until_stockout"] or Decimal("999.00"),
                "unit_cost": to_money(prod.cost_price if prod.cost_price is not None else prod.price),
                "selling_price": to_money(prod.price),
                "offers": offers_by_pid.get(pid, []),
            }
        )

    mode = (solver_mode or getattr(Config, "SMART_BUY_SOLVER", "greedy")).strip().lower()
    if mode == "milp":
        try:
            from app.services.smart_buy_milp import solve_smart_buy_milp

            return solve_smart_buy_milp(sku_inputs, budget_inr, include_unlinked_skus=include_unlinked_skus)
        except Exception:
            pass

    return solve_smart_buy_greedy(sku_inputs, budget_inr, include_unlinked_skus=include_unlinked_skus)
