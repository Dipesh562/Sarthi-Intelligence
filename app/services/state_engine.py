from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from app.extensions import db
from app.models import DailySKUState, InventoryMovement, LostSale, Product, Transaction
from app.utils.decimal_math import to_money, to_qty

IST_TZ = timezone(timedelta(hours=5, minutes=30))

TIER_0_COLD = "TIER_0_COLD"
TIER_1_VELOCITY = "TIER_1_VELOCITY"
TIER_2_PATTERN = "TIER_2_PATTERN"


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _ist_day_bounds_utc(target_date: date) -> Tuple[datetime, datetime]:
    start_ist = datetime.combine(target_date, time.min, tzinfo=IST_TZ)
    end_ist = start_ist + timedelta(days=1)
    return start_ist.astimezone(timezone.utc), end_ist.astimezone(timezone.utc)


def compute_daily_state_for_store(
    store_id: int,
    target_date: Optional[date] = None,
    *,
    commit: bool = True,
) -> Dict[str, Any]:
    """
    Materializes idempotent IST-day business state snapshots (`daily_sku_states`)
    for every active SKU in `store_id` using pure Decimal arithmetic (R-1).
    """
    snap_date = target_date or datetime.now(IST_TZ).date()
    start_utc, end_utc = _ist_day_bounds_utc(snap_date)
    now_utc = datetime.now(timezone.utc)

    products = (
        Product.query.filter_by(store_id=store_id, is_active=True)
        .order_by(Product.product_id.asc())
        .all()
    )

    movements = InventoryMovement.query.filter(
        InventoryMovement.store_id == store_id,
    ).all()
    lost_sales = LostSale.query.filter(
        LostSale.store_id == store_id,
    ).all()

    day_sold: Dict[int, Decimal] = {}
    day_received: Dict[int, Decimal] = {}
    day_net_delta: Dict[int, Decimal] = {}
    post_day_delta: Dict[int, Decimal] = {}

    for m in movements:
        if not m.created_at:
            continue
        ts_utc = _ensure_utc(m.created_at)
        qty_dec = to_qty(m.quantity)
        # Reconciled signed movement delta (legacy positive SALE handled defensively)
        signed_qty = -abs(qty_dec) if m.movement_type == "SALE" else qty_dec

        if start_utc <= ts_utc < end_utc:
            pid = m.product_id
            day_net_delta[pid] = to_qty(day_net_delta.get(pid, Decimal("0.000")) + signed_qty)
            if m.movement_type == "SALE":
                day_sold[pid] = to_qty(day_sold.get(pid, Decimal("0.000")) + abs(qty_dec))
            elif m.movement_type == "STOCK_IN":
                day_received[pid] = to_qty(day_received.get(pid, Decimal("0.000")) + qty_dec)
        elif ts_utc >= end_utc:
            pid = m.product_id
            post_day_delta[pid] = to_qty(post_day_delta.get(pid, Decimal("0.000")) + signed_qty)

    day_lost: Dict[int, Decimal] = {}
    for ls in lost_sales:
        if ls.product_id is None or not ls.created_at:
            continue
        ts_utc = _ensure_utc(ls.created_at)
        if start_utc <= ts_utc < end_utc:
            pid = ls.product_id
            day_lost[pid] = to_qty(day_lost.get(pid, Decimal("0.000")) + to_qty(ls.requested_qty))

    existing_rows = {
        row.product_id: row
        for row in DailySKUState.query.filter_by(store_id=store_id, snapshot_date=snap_date).all()
    }

    snapshots: List[Dict[str, Any]] = []
    for prod in products:
        pid = prod.product_id
        current_stock = to_qty(prod.inventory.quantity_on_hand) if prod.inventory else Decimal("0.000")
        closing_stock = to_qty(current_stock - post_day_delta.get(pid, Decimal("0.000")))
        opening_stock = to_qty(closing_stock - day_net_delta.get(pid, Decimal("0.000")))
        sold_qty = day_sold.get(pid, Decimal("0.000"))
        received_qty = day_received.get(pid, Decimal("0.000"))
        lost_qty = day_lost.get(pid, Decimal("0.000"))
        was_oos = (closing_stock <= Decimal("0.000")) or (opening_stock <= Decimal("0.000"))

        cost_dec = to_money(prod.cost_price) if prod.cost_price is not None else None
        sell_dec = to_money(prod.price)
        unit_val = cost_dec if cost_dec is not None else sell_dec
        pos_stock = closing_stock if closing_stock > Decimal("0.000") else Decimal("0.000")
        trapped_cap = to_money(pos_stock * unit_val)

        row = existing_rows.get(pid)
        if row is None:
            row = DailySKUState(
                store_id=store_id,
                product_id=pid,
                snapshot_date=snap_date,
            )
            db.session.add(row)

        row.opening_stock = opening_stock
        row.units_sold = sold_qty
        row.units_received = received_qty
        row.lost_sales_qty = lost_qty
        row.closing_stock = closing_stock
        row.was_out_of_stock = was_oos
        row.unit_cost_price = cost_dec
        row.unit_selling_price = sell_dec
        row.trapped_capital_amount = trapped_cap
        row.computed_at = now_utc

        db.session.flush()
        snapshots.append(row.to_dict())

    if commit:
        db.session.commit()

    return {
        "store_id": store_id,
        "snapshot_date": snap_date.isoformat(),
        "sku_count": len(snapshots),
        "states": snapshots,
    }


def get_store_data_maturity(
    store_id: int,
    as_of_date: Optional[date] = None,
    pattern_backtest_passed: bool = False,
) -> Dict[str, Any]:
    """
    Canonical Data Maturity classifier (C6 / R-5) shared by forecasting, briefing, and API:
      - TIER_0_COLD: active_billing_days_total < 7 OR dcs_score < 0.60 (< 3 active days in last 7d)
      - TIER_2_PATTERN: active_billing_days_total >= 60 AND dcs_score >= 0.70 AND pattern_backtest_passed
      - TIER_1_VELOCITY: otherwise
    """
    ref_date = as_of_date or datetime.now(IST_TZ).date()
    win_start = ref_date - timedelta(days=6)

    txns = (
        db.session.query(Transaction.created_at)
        .filter(Transaction.store_id == store_id)
        .all()
    )
    active_dates = set()
    for (ts,) in txns:
        if not ts:
            continue
        ist_d = _ensure_utc(ts).astimezone(IST_TZ).date()
        if ist_d <= ref_date:
            active_dates.add(ist_d)

    active_total = len(active_dates)
    active_7d = sum(1 for d in active_dates if win_start <= d <= ref_date)

    raw_dcs = (Decimal(active_7d) / Decimal("5")).quantize(Decimal("0.01"))
    dcs_score = Decimal("1.00") if raw_dcs > Decimal("1.00") else raw_dcs

    if active_total < 7 or dcs_score < Decimal("0.60"):
        tier = TIER_0_COLD
        allow_velocity = False
        allow_pattern = False
    elif active_total >= 60 and dcs_score >= Decimal("0.70") and pattern_backtest_passed:
        tier = TIER_2_PATTERN
        allow_velocity = True
        allow_pattern = True
    else:
        tier = TIER_1_VELOCITY
        allow_velocity = True
        allow_pattern = False

    return {
        "store_id": store_id,
        "as_of_date": ref_date.isoformat(),
        "tier": tier,
        "active_billing_days_total": active_total,
        "active_billing_days_7d": active_7d,
        "dcs_score": dcs_score,
        "allow_velocity_forecasts": allow_velocity,
        "allow_pattern_forecasts": allow_pattern,
    }
