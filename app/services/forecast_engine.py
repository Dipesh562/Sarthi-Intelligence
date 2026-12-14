from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from config import Config
from app.extensions import db
from app.models import DailySKUState, DemandForecastLog, Product
from app.services.intermittent_forecast import (
    classify_demand_syntetos_boylan,
    dow_ewma_decimal,
    sba_croston_decimal,
    tsb_decimal,
)
from app.services.state_engine import IST_TZ, TIER_0_COLD, TIER_2_PATTERN, get_store_data_maturity
from app.utils.decimal_math import to_money, to_qty

LOST_SALE_DAMPENING_ALPHA = Decimal("0.80")
VELOCITY_7D_WEIGHT = Decimal("0.60")
VELOCITY_14D_WEIGHT = Decimal("0.40")
MIN_VELOCITY_DENOM = Decimal("0.01")


def _is_fully_oos_day(row: DailySKUState) -> bool:
    """
    Returns True ONLY when the SKU was out of stock for the entire day:
    opening_stock <= 0, units_sold == 0, and units_received == 0.
    Lost sales logged on fully-OOS days MUST NOT enter censored velocity numerator.
    """
    return (
        bool(row.was_out_of_stock)
        and to_qty(row.opening_stock) <= Decimal("0.000")
        and to_qty(row.units_sold) <= Decimal("0.000")
        and to_qty(row.units_received) <= Decimal("0.000")
    )


def compute_winsorization_cap(series: List[Decimal]) -> Optional[Decimal]:
    """
    Computes P95 cap across non-zero demand days in pure Decimal.
    Falls back to `median * 4` when < 7 non-zero days exist.
    """
    nz = sorted(x for x in series if x > Decimal("0"))
    n = len(nz)
    if n == 0:
        return None
    if n < 7:
        mid = n // 2
        median = nz[mid] if n % 2 == 1 else (nz[mid - 1] + nz[mid]) / Decimal("2")
        return (median * Decimal("4")).quantize(Decimal("0.0001"))

    pos = Decimal(n - 1) * Decimal("0.95")
    lo = int(pos)
    hi = min(n - 1, lo + 1)
    frac = pos - Decimal(lo)
    cap = nz[lo] + (nz[hi] - nz[lo]) * frac
    return cap.quantize(Decimal("0.0001"))


def _winsorize_rows(rows: List[DailySKUState]) -> Dict[date, Decimal]:
    """Returns date -> winsorized `units_sold` computed strictly over available rows."""
    raw_sold = [to_qty(r.units_sold) for r in rows]
    cap = compute_winsorization_cap(raw_sold)
    out: Dict[date, Decimal] = {}
    for r in rows:
        sold = to_qty(r.units_sold)
        out[r.snapshot_date] = min(sold, cap) if cap is not None else sold
    return out


def _window_censored_velocity(
    rows: List[DailySKUState],
    winsorized_sold_by_date: Dict[date, Decimal],
) -> Decimal:
    """
    Computes V_w = (SUM(winsorized_sold_in_stock) + 0.80 * SUM(lost_in_stock)) / max(1, in_stock_days).
    Lost sales on fully out-of-stock days do NOT enter the numerator or denominator.
    """
    in_stock_days = 0
    numerator = Decimal("0.0000")
    for r in rows:
        if _is_fully_oos_day(r):
            continue
        in_stock_days += 1
        sold = winsorized_sold_by_date.get(r.snapshot_date, to_qty(r.units_sold))
        lost = to_qty(r.lost_sales_qty)
        numerator += sold + (LOST_SALE_DAMPENING_ALPHA * lost)

    if in_stock_days == 0:
        return Decimal("0.0000")
    return (numerator / Decimal(in_stock_days)).quantize(Decimal("0.0001"))


def get_incoming_po_qty(store_id: int, product_id: int) -> Decimal:
    """
    Returns remaining unreceived quantity across APPROVED, DISPATCHED, and PARTIALLY_RECEIVED
    Purchase Orders for `(store_id, product_id)` in pure Decimal.
    """
    from app.models import PurchaseOrder, PurchaseOrderItem

    rows = (
        db.session.query(PurchaseOrderItem.ordered_qty, PurchaseOrderItem.received_qty)
        .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderItem.po_id)
        .filter(
            PurchaseOrder.store_id == store_id,
            PurchaseOrder.status.in_(("APPROVED", "DISPATCHED", "PARTIALLY_RECEIVED")),
            PurchaseOrderItem.product_id == product_id,
        )
        .all()
    )
    total = Decimal("0.000")
    for ordered_q, received_q in rows:
        rem = to_qty(ordered_q) - to_qty(received_q)
        if rem > Decimal("0.000"):
            total = to_qty(total + rem)
    return total


def compute_sku_forecast_from_states(
    rows_asc: List[DailySKUState],
    ref_date: date,
    current_stock: Decimal,
    incoming_po_qty: Decimal = Decimal("0.000"),
    *,
    store_tier: str = "TIER_1_VELOCITY",
    allow_tier2: bool = False,
) -> Dict[str, Any]:
    """Pure-Decimal forecast calculation for a single SKU from DailySKUState history."""
    if store_tier == TIER_0_COLD:
        return {
            "data_confidence_status": "COLD_START",
            "rolling_7d_velocity": None,
            "rolling_14d_velocity": None,
            "censored_daily_velocity": None,
            "days_until_stockout": None,
            "forecast_model_used": "COLD_START",
            "demand_classification": "COLD_START",
            "stockout_risk": "UNKNOWN_COLD_START",
        }

    rows_30 = [r for r in rows_asc if (ref_date - timedelta(days=29)) <= r.snapshot_date <= ref_date]
    rows_14 = [r for r in rows_30 if (ref_date - timedelta(days=13)) <= r.snapshot_date <= ref_date]
    rows_7 = [r for r in rows_14 if (ref_date - timedelta(days=6)) <= r.snapshot_date <= ref_date]

    winsorized_map = _winsorize_rows(rows_30)
    v_7 = _window_censored_velocity(rows_7, winsorized_map)
    v_14 = _window_censored_velocity(rows_14, winsorized_map)
    v_blend = ((VELOCITY_7D_WEIGHT * v_7) + (VELOCITY_14D_WEIGHT * v_14)).quantize(Decimal("0.0001"))

    # Syntetos-Boylan demand classification over in-stock days
    in_stock_rows = [r for r in rows_30 if not _is_fully_oos_day(r)]
    in_stock_series = [
        (winsorized_map.get(r.snapshot_date, to_qty(r.units_sold)) + LOST_SALE_DAMPENING_ALPHA * to_qty(r.lost_sales_qty))
        for r in in_stock_rows
    ]
    cls_info = classify_demand_syntetos_boylan(in_stock_series)
    chosen_model = cls_info["recommended_model"]

    if chosen_model == "SBA_CROSTON" and len(in_stock_series) >= 4:
        final_v = sba_croston_decimal(in_stock_series)
    elif chosen_model == "TSB" and len(in_stock_series) >= 4:
        final_v = tsb_decimal(in_stock_series)
    elif (
        chosen_model == "CENSORED_MA"
        and store_tier == TIER_2_PATTERN
        and allow_tier2
        and getattr(Config, "ENABLE_TIER2_FORECAST", True)
        and len(in_stock_rows) >= 14
    ):
        dated_series = [
            (r.snapshot_date, winsorized_map.get(r.snapshot_date, to_qty(r.units_sold)) + LOST_SALE_DAMPENING_ALPHA * to_qty(r.lost_sales_qty))
            for r in in_stock_rows
        ]
        chosen_model = "TIER2_DOW_EWMA"
        final_v = dow_ewma_decimal(dated_series, ref_date, v_blend)
    else:
        chosen_model = "CENSORED_MA"
        final_v = v_blend

    final_v = max(Decimal("0.0000"), final_v.quantize(Decimal("0.0001")))
    available = to_qty(current_stock) + to_qty(incoming_po_qty)

    if final_v <= Decimal("0.0000"):
        days_out = Decimal("999.00")
        risk = "NO_RECENT_DEMAND"
    else:
        denom = final_v if final_v >= MIN_VELOCITY_DENOM else MIN_VELOCITY_DENOM
        days_out = (available / denom).quantize(Decimal("0.01"))
        if days_out <= Decimal("3.00"):
            risk = "CRITICAL_STOCKOUT_RISK"
        elif days_out <= Decimal("7.00"):
            risk = "LOW_COVER"
        else:
            risk = "NORMAL"

    return {
        "data_confidence_status": "READY",
        "rolling_7d_velocity": v_7,
        "rolling_14d_velocity": v_14,
        "censored_daily_velocity": final_v,
        "days_until_stockout": days_out,
        "forecast_model_used": chosen_model,
        "demand_classification": cls_info["classification"],
        "stockout_risk": risk,
    }


def compute_store_forecasts(
    store_id: int,
    as_of_date: Optional[date] = None,
    *,
    pattern_backtest_passed: bool = False,
    persist_states: bool = True,
    log_horizon: bool = False,
) -> Dict[str, Any]:
    ref_date = as_of_date or datetime.now(IST_TZ).date()
    maturity = get_store_data_maturity(
        store_id,
        as_of_date=ref_date,
        pattern_backtest_passed=pattern_backtest_passed,
    )

    products = (
        Product.query.filter_by(store_id=store_id, is_active=True)
        .order_by(Product.product_id.asc())
        .all()
    )
    start_window = ref_date - timedelta(days=29)
    all_states = (
        DailySKUState.query.filter(
            DailySKUState.store_id == store_id,
            DailySKUState.snapshot_date >= start_window,
            DailySKUState.snapshot_date <= ref_date,
        )
        .order_by(DailySKUState.snapshot_date.asc())
        .all()
    )

    by_pid: Dict[int, List[DailySKUState]] = {}
    for row in all_states:
        by_pid.setdefault(row.product_id, []).append(row)

    items_out: List[Dict[str, Any]] = []
    for prod in products:
        pid = prod.product_id
        sku_rows = by_pid.get(pid, [])
        curr_stock = to_qty(prod.inventory.quantity_on_hand) if prod.inventory else Decimal("0.000")
        incoming_po = get_incoming_po_qty(store_id, pid)

        fc = compute_sku_forecast_from_states(
            sku_rows,
            ref_date,
            curr_stock,
            incoming_po,
            store_tier=maturity["tier"],
            allow_tier2=maturity["allow_pattern_forecasts"],
        )

        # Persist forecast values onto target date's DailySKUState if row exists
        if persist_states and sku_rows and sku_rows[-1].snapshot_date == ref_date:
            latest = sku_rows[-1]
            latest.rolling_7d_velocity = fc["rolling_7d_velocity"]
            latest.rolling_14d_velocity = fc["rolling_14d_velocity"]
            latest.censored_daily_velocity = fc["censored_daily_velocity"]
            latest.days_until_stockout = fc["days_until_stockout"]
            latest.forecast_model_used = fc["forecast_model_used"]

        if log_horizon and maturity["allow_velocity_forecasts"] and fc["censored_daily_velocity"] is not None:
            pred_qty = to_qty(fc["censored_daily_velocity"] * Decimal("7"))
            existing_log = DemandForecastLog.query.filter_by(
                store_id=store_id,
                product_id=pid,
                forecast_date=ref_date,
                horizon_days=7,
            ).first()
            if existing_log is None:
                db.session.add(
                    DemandForecastLog(
                        store_id=store_id,
                        product_id=pid,
                        forecast_date=ref_date,
                        horizon_days=7,
                        model_used=fc["forecast_model_used"],
                        predicted_demand_qty=pred_qty,
                    )
                )
            else:
                existing_log.model_used = fc["forecast_model_used"]
                existing_log.predicted_demand_qty = pred_qty

        items_out.append(
            {
                "product_id": pid,
                "name": prod.name,
                "unit": prod.unit,
                "current_stock": curr_stock,
                "incoming_po_qty": incoming_po,
                "censored_velocity": fc["censored_daily_velocity"],
                "rolling_7d_velocity": fc["rolling_7d_velocity"],
                "rolling_14d_velocity": fc["rolling_14d_velocity"],
                "days_until_stockout": fc["days_until_stockout"],
                "model_used": fc["forecast_model_used"],
                "demand_classification": fc["demand_classification"],
                "stockout_risk": fc["stockout_risk"],
            }
        )

    if persist_states or log_horizon:
        db.session.commit()

    # Sort urgently: CRITICAL_STOCKOUT_RISK & lowest days_until_stockout first
    def _sort_key(it: Dict[str, Any]):
        d = it["days_until_stockout"]
        return (1, Decimal("999999")) if d is None else (0, d)

    items_out.sort(key=_sort_key)

    return {
        "data_maturity": maturity,
        "items": items_out,
        "accuracy_summary": summarize_forecast_accuracy(store_id),
    }


def evaluate_past_forecasts(
    store_id: int,
    as_of_date: Optional[date] = None,
) -> Dict[str, Any]:
    """
    Evaluates unevaluated DemandForecastLog rows whose evaluation horizon has elapsed.
    Uses C9 metrics: MAE, WAPE, MASE, ape_percent (NULL when actual == 0).
    """
    ref_date = as_of_date or datetime.now(IST_TZ).date()
    pending = DemandForecastLog.query.filter(
        DemandForecastLog.store_id == store_id,
        DemandForecastLog.evaluated_at.is_(None),
    ).all()

    now_utc = datetime.now(timezone.utc)
    evaluated_count = 0

    for log in pending:
        eval_end = log.forecast_date + timedelta(days=int(log.horizon_days))
        if eval_end > ref_date:
            continue

        eval_start = log.forecast_date + timedelta(days=1)
        prev_start = eval_start - timedelta(days=int(log.horizon_days))
        prev_end = log.forecast_date

        states = DailySKUState.query.filter(
            DailySKUState.store_id == store_id,
            DailySKUState.product_id == log.product_id,
            DailySKUState.snapshot_date >= prev_start,
            DailySKUState.snapshot_date <= eval_end,
        ).all()

        actual_qty = Decimal("0.000")
        prev_qty = Decimal("0.000")
        for st in states:
            if eval_start <= st.snapshot_date <= eval_end:
                actual_qty = to_qty(actual_qty + to_qty(st.units_sold))
            elif prev_start <= st.snapshot_date <= prev_end:
                prev_qty = to_qty(prev_qty + to_qty(st.units_sold))

        pred_qty = to_qty(log.predicted_demand_qty)
        abs_err = to_qty(abs(pred_qty - actual_qty))
        naive_err = to_qty(abs(actual_qty - prev_qty))

        # C9: ape_percent MUST be NULL when actual == 0
        ape: Optional[Decimal] = None
        if actual_qty > Decimal("0.000"):
            ape = ((abs_err / actual_qty) * Decimal("100")).quantize(Decimal("0.01"))

        log.actual_demand_qty = actual_qty
        log.absolute_error = abs_err
        log.naive_baseline_error = naive_err
        log.ape_percent = ape
        log.evaluated_at = now_utc
        evaluated_count += 1

    if evaluated_count > 0:
        db.session.commit()

    return {"evaluated_count": evaluated_count, "summary": summarize_forecast_accuracy(store_id)}


def summarize_forecast_accuracy(store_id: int) -> Dict[str, Any]:
    """Summarizes C9 evaluation metrics cleanly in pure Decimal."""
    evals = DemandForecastLog.query.filter(
        DemandForecastLog.store_id == store_id,
        DemandForecastLog.evaluated_at.isnot(None),
    ).all()

    if not evals:
        return {
            "evaluated_count": 0,
            "mae": None,
            "wape": None,
            "mase": None,
            "simulated_stockout_days": 0,
            "simulated_excess_stock_inr": Decimal("0.00"),
        }

    sum_abs = Decimal("0.000")
    sum_act = Decimal("0.000")
    sum_naive = Decimal("0.000")
    sim_stockout_events = 0
    sim_excess_inr = Decimal("0.00")

    prod_ids = list({e.product_id for e in evals})
    cost_map = {
        p.product_id: to_money(p.cost_price if p.cost_price is not None else p.price)
        for p in Product.query.filter(Product.product_id.in_(prod_ids)).all()
    }

    for e in evals:
        pred = to_qty(e.predicted_demand_qty)
        act = to_qty(e.actual_demand_qty or Decimal("0.000"))
        abs_e = to_qty(e.absolute_error or Decimal("0.000"))
        naive_e = to_qty(e.naive_baseline_error or Decimal("0.000"))

        sum_abs += abs_e
        sum_act += act
        sum_naive += naive_e

        if pred < act:
            sim_stockout_events += 1
        elif pred > act:
            excess_qty = to_qty(pred - act)
            sim_excess_inr = to_money(sim_excess_inr + (excess_qty * cost_map.get(e.product_id, Decimal("0.00"))))

    n = Decimal(len(evals))
    mae = (sum_abs / n).quantize(Decimal("0.001"))
    wape = ((sum_abs / sum_act) * Decimal("100")).quantize(Decimal("0.01")) if sum_act > Decimal("0") else None
    mase = (sum_abs / sum_naive).quantize(Decimal("0.01")) if sum_naive > Decimal("0") else None

    return {
        "evaluated_count": len(evals),
        "mae": mae,
        "wape": wape,
        "mase": mase,
        "simulated_stockout_days": sim_stockout_events,
        "simulated_excess_stock_inr": sim_excess_inr,
    }


def get_accuracy_calibration_report(store_id: int, window_days: int = 30) -> Dict[str, Any]:
    """
    Phase 7 / P7-2 Forecast Calibration & Recommendation Acceptance summary:
    Evaluates any pending eligible logs, computes rolling C9 metrics over `window_days`,
    surfaces top over/under-forecasted SKUs, and checks Tier-2 backtest eligibility.
    """
    from app.models import CopilotRecommendation

    ref_date = datetime.now(IST_TZ).date()
    evaluate_past_forecasts(store_id, as_of_date=ref_date)

    win_days = max(1, min(365, int(window_days)))
    cutoff_date = ref_date - timedelta(days=win_days)

    evals = (
        DemandForecastLog.query.filter(
            DemandForecastLog.store_id == store_id,
            DemandForecastLog.evaluated_at.isnot(None),
            DemandForecastLog.forecast_date >= cutoff_date,
        )
        .order_by(DemandForecastLog.forecast_date.desc())
        .all()
    )

    maturity = get_store_data_maturity(store_id, as_of_date=ref_date)
    recs = CopilotRecommendation.query.filter_by(store_id=store_id).all()
    acc_counts = {"SHOWN": 0, "ACCEPTED": 0, "MODIFIED": 0, "DISMISSED": 0}
    for r in recs:
        key = r.merchant_action if r.merchant_action in acc_counts else "SHOWN"
        acc_counts[key] += 1
    acted_total = acc_counts["ACCEPTED"] + acc_counts["MODIFIED"] + acc_counts["DISMISSED"]
    accept_rate = (
        ((Decimal(acc_counts["ACCEPTED"] + acc_counts["MODIFIED"]) / Decimal(acted_total)) * Decimal("100")).quantize(Decimal("0.01"))
        if acted_total > 0
        else None
    )

    acceptance_summary = {
        "total_recommendations": len(recs),
        "shown": acc_counts["SHOWN"],
        "accepted": acc_counts["ACCEPTED"],
        "modified": acc_counts["MODIFIED"],
        "dismissed": acc_counts["DISMISSED"],
        "acceptance_rate_pct": accept_rate,
    }

    if not evals:
        return {
            "window_days": win_days,
            "data_maturity": maturity,
            "tier2_eligible": maturity["active_billing_days_total"] >= 60 and to_money(maturity["dcs_score"]) >= Decimal("0.70"),
            "evaluated_count": 0,
            "mae": None,
            "wape": None,
            "mase": None,
            "simulated_stockout_days": 0,
            "simulated_excess_stock_inr": Decimal("0.00"),
            "top_over_forecasted": [],
            "top_under_forecasted": [],
            "recommendation_acceptance": acceptance_summary,
        }

    sum_abs = Decimal("0.000")
    sum_act = Decimal("0.000")
    sum_naive = Decimal("0.000")
    sim_stockout = 0
    sim_excess_inr = Decimal("0.00")

    prod_ids = list({e.product_id for e in evals})
    prods_map = {p.product_id: p for p in Product.query.filter(Product.product_id.in_(prod_ids)).all()}
    per_sku_bias: Dict[int, Decimal] = {}

    for e in evals:
        pred = to_qty(e.predicted_demand_qty)
        act = to_qty(e.actual_demand_qty or Decimal("0.000"))
        abs_e = to_qty(e.absolute_error or Decimal("0.000"))
        naive_e = to_qty(e.naive_baseline_error or Decimal("0.000"))
        sum_abs += abs_e
        sum_act += act
        sum_naive += naive_e

        bias = to_qty(pred - act)
        per_sku_bias[e.product_id] = to_qty(per_sku_bias.get(e.product_id, Decimal("0.000")) + bias)

        if pred < act:
            sim_stockout += 1
        elif pred > act:
            p = prods_map.get(e.product_id)
            c = to_money(p.cost_price if (p and p.cost_price is not None) else (p.price if p else Decimal("0.00")))
            sim_excess_inr = to_money(sim_excess_inr + (to_qty(pred - act) * c))

    n = Decimal(len(evals))
    mae = (sum_abs / n).quantize(Decimal("0.001"))
    wape = ((sum_abs / sum_act) * Decimal("100")).quantize(Decimal("0.01")) if sum_act > Decimal("0") else None
    mase = (sum_abs / sum_naive).quantize(Decimal("0.01")) if sum_naive > Decimal("0") else None

    over = [
        {"product_id": pid, "name": prods_map[pid].name if pid in prods_map else f"SKU #{pid}", "net_bias_qty": b}
        for pid, b in per_sku_bias.items()
        if b > Decimal("0.000")
    ]
    over.sort(key=lambda x: x["net_bias_qty"], reverse=True)

    under = [
        {"product_id": pid, "name": prods_map[pid].name if pid in prods_map else f"SKU #{pid}", "net_bias_qty": b}
        for pid, b in per_sku_bias.items()
        if b < Decimal("0.000")
    ]
    under.sort(key=lambda x: x["net_bias_qty"])

    return {
        "window_days": win_days,
        "data_maturity": maturity,
        "tier2_eligible": maturity["active_billing_days_total"] >= 60 and to_money(maturity["dcs_score"]) >= Decimal("0.70"),
        "evaluated_count": len(evals),
        "mae": mae,
        "wape": wape,
        "mase": mase,
        "simulated_stockout_days": sim_stockout,
        "simulated_excess_stock_inr": sim_excess_inr,
        "top_over_forecasted": over[:5],
        "top_under_forecasted": under[:5],
        "recommendation_acceptance": acceptance_summary,
    }
