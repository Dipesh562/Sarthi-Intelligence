from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from app.extensions import db
from app.models import Product, PurchaseOrder, PurchaseOrderItem, Supplier, SupplierProduct
from app.utils.decimal_math import to_money, to_qty

EWMA_LAMBDA = Decimal("0.25")
VALID_PO_TRANSITIONS = {
    "DRAFT": {"APPROVED", "CANCELLED"},
    "APPROVED": {"DISPATCHED", "PARTIALLY_RECEIVED", "RECEIVED", "CANCELLED"},
    "DISPATCHED": {"PARTIALLY_RECEIVED", "RECEIVED"},
    "PARTIALLY_RECEIVED": {"PARTIALLY_RECEIVED", "RECEIVED"},
    "RECEIVED": set(),
    "CANCELLED": set(),
}


def compute_supplier_ewma_scores(
    *,
    old_on_time: Decimal,
    old_fulfillment: Decimal,
    old_price_stability: Decimal,
    actual_days: int,
    promised_days: int,
    total_ordered_qty: Decimal,
    total_received_qty: Decimal,
    price_pairs: List[Tuple[Decimal, Decimal]],
    received_fraction: Optional[Decimal] = None,
) -> Dict[str, Decimal]:
    """
    Pure-Decimal ADR-C7 EWMA (lambda=0.25) supplier reliability rules,
    weighted by partial-delivery received fraction when < 1.0:
      - on_time_score = max(0, 100 - 20 * max(0, actual_days - promised_days))
      - fulfillment_score = min(100, (total_received_qty / total_ordered_qty) * 100)
      - line_dev_pct = |actual_cost - quoted_cost| / max(0.01, quoted_cost) * 100
      - order_price_score = max(0, 100 - 5 * avg_line_dev_pct)
      - composite = 0.45 * on_time + 0.35 * fulfillment + 0.20 * price_stability
    """
    delay = max(0, int(actual_days) - int(promised_days))
    on_time_obs = max(Decimal("0.00"), Decimal("100.00") - (Decimal("20.00") * Decimal(delay)))

    ord_q = to_qty(total_ordered_qty)
    rec_q = max(Decimal("0.000"), to_qty(total_received_qty))
    if ord_q <= Decimal("0.000"):
        fulfill_obs = Decimal("100.00")
        frac = Decimal("1.00")
    else:
        raw_fulfill = (rec_q / ord_q) * Decimal("100.00")
        fulfill_obs = min(Decimal("100.00"), raw_fulfill.quantize(Decimal("0.01")))
        frac = min(Decimal("1.00"), max(Decimal("0.00"), (rec_q / ord_q).quantize(Decimal("0.0001"))))

    if received_fraction is not None:
        frac = min(Decimal("1.00"), max(Decimal("0.00"), Decimal(str(received_fraction))))

    eff_lambda = (EWMA_LAMBDA * frac).quantize(Decimal("0.0001"))
    one_minus = Decimal("1.0000") - eff_lambda

    if price_pairs:
        devs = []
        for quoted_c, actual_c in price_pairs:
            q_c = to_money(quoted_c)
            a_c = to_money(actual_c)
            denom = q_c if q_c >= Decimal("0.01") else Decimal("0.01")
            dev_pct = (abs(a_c - q_c) / denom) * Decimal("100.00")
            devs.append(dev_pct)
        avg_dev = sum(devs, Decimal("0.00")) / Decimal(len(devs))
        price_obs = max(Decimal("0.00"), Decimal("100.00") - (Decimal("5.00") * avg_dev))
    else:
        price_obs = to_money(old_price_stability)

    new_on_time = ((eff_lambda * on_time_obs) + (one_minus * to_money(old_on_time))).quantize(Decimal("0.01"))
    new_fulfill = ((eff_lambda * fulfill_obs) + (one_minus * to_money(old_fulfillment))).quantize(Decimal("0.01"))
    new_price = ((eff_lambda * price_obs) + (one_minus * to_money(old_price_stability))).quantize(Decimal("0.01"))

    composite = (
        (Decimal("0.45") * new_on_time)
        + (Decimal("0.35") * new_fulfill)
        + (Decimal("0.20") * new_price)
    ).quantize(Decimal("0.01"))

    return {
        "on_time_delivery_rate": new_on_time,
        "fulfillment_rate": new_fulfill,
        "price_stability_score": new_price,
        "composite_reliability_score": composite,
    }


def apply_supplier_reliability_update(
    supplier: Supplier,
    *,
    actual_days: int,
    promised_days: int,
    total_ordered_qty: Decimal,
    total_received_qty: Decimal,
    price_pairs: List[Tuple[Decimal, Decimal]],
    received_fraction: Optional[Decimal] = None,
    completed_order: bool = True,
) -> Dict[str, Decimal]:
    scores = compute_supplier_ewma_scores(
        old_on_time=to_money(supplier.on_time_delivery_rate),
        old_fulfillment=to_money(supplier.fulfillment_rate),
        old_price_stability=to_money(supplier.price_stability_score),
        actual_days=actual_days,
        promised_days=promised_days,
        total_ordered_qty=total_ordered_qty,
        total_received_qty=total_received_qty,
        price_pairs=price_pairs,
        received_fraction=received_fraction,
    )
    supplier.on_time_delivery_rate = scores["on_time_delivery_rate"]
    supplier.fulfillment_rate = scores["fulfillment_rate"]
    supplier.price_stability_score = scores["price_stability_score"]
    supplier.composite_reliability_score = scores["composite_reliability_score"]
    if completed_order:
        supplier.total_orders_completed = int(supplier.total_orders_completed or 0) + 1
    return scores


class SupplierEngine:
    @staticmethod
    def list_suppliers(store_id: int) -> List[Supplier]:
        return Supplier.query.filter_by(store_id=store_id, is_active=True).order_by(Supplier.name.asc()).all()

    @staticmethod
    def create_supplier(store_id: int, data: Dict[str, Any]) -> Supplier:
        name = str(data.get("name") or "").strip()
        if not name:
            raise ValueError("Supplier name is required.")
        sup = Supplier(
            store_id=store_id,
            name=name,
            phone_whatsapp=(str(data.get("phone_whatsapp")).strip() if data.get("phone_whatsapp") else None),
            ondc_seller_id=(str(data.get("ondc_seller_id")).strip() if data.get("ondc_seller_id") else None),
            default_lead_time_days=max(0, int(data.get("default_lead_time_days", 2))),
            min_order_value_inr=max(Decimal("0.00"), to_money(data.get("min_order_value_inr", 0))),
            delivery_fee_inr=max(Decimal("0.00"), to_money(data.get("delivery_fee_inr", 0))),
        )
        db.session.add(sup)
        db.session.commit()
        return sup

    @staticmethod
    def upsert_supplier_product(store_id: int, supplier_id: int, data: Dict[str, Any]) -> SupplierProduct:
        sup = Supplier.query.filter_by(store_id=store_id, id=supplier_id, is_active=True).first()
        if not sup:
            raise LookupError("Supplier not found.")
        product_id = int(data["product_id"])
        prod = Product.query.filter_by(store_id=store_id, product_id=product_id, is_active=True).first()
        if not prod:
            raise LookupError("Product not found in store.")

        cost = to_money(data["quoted_unit_cost"])
        if cost <= Decimal("0.00"):
            raise ValueError("quoted_unit_cost must be > 0.")
        moq = max(Decimal("0.001"), to_qty(data.get("moq_qty", "1.000")))
        pack = max(Decimal("0.001"), to_qty(data.get("pack_size_multiple", "1.000")))
        lead = max(0, int(data.get("lead_time_days", sup.default_lead_time_days)))

        link = SupplierProduct.query.filter_by(
            store_id=store_id,
            supplier_id=supplier_id,
            product_id=product_id,
        ).first()
        if link is None:
            link = SupplierProduct(
                store_id=store_id,
                supplier_id=supplier_id,
                product_id=product_id,
                quoted_unit_cost=cost,
                moq_qty=moq,
                pack_size_multiple=pack,
                lead_time_days=lead,
            )
            db.session.add(link)
        else:
            link.quoted_unit_cost = cost
            link.moq_qty = moq
            link.pack_size_multiple = pack
            link.lead_time_days = lead
        db.session.commit()
        return link

    @staticmethod
    def create_draft_po(
        store_id: int,
        user_id: int,
        *,
        supplier_id: Optional[int],
        items: List[Dict[str, Any]],
        budget_cap_inr: Optional[Decimal] = None,
        notes: Optional[str] = None,
    ) -> PurchaseOrder:
        if not items:
            raise ValueError("At least one PO line item is required.")

        sup: Optional[Supplier] = None
        delivery_fee = Decimal("0.00")
        if supplier_id is not None:
            sup = Supplier.query.filter_by(store_id=store_id, id=int(supplier_id), is_active=True).first()
            if not sup:
                raise LookupError("Supplier not found in active store.")
            delivery_fee = to_money(sup.delivery_fee_inr)

        po_num = f"PO-{store_id}-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
        po = PurchaseOrder(
            store_id=store_id,
            supplier_id=sup.id if sup else None,
            po_number=po_num,
            status="DRAFT",
            budget_cap_inr=to_money(budget_cap_inr) if budget_cap_inr is not None else None,
            delivery_fee_inr=delivery_fee,
            notes=notes,
            created_by_user_id=user_id,
        )
        db.session.add(po)
        db.session.flush()

        items_sum = Decimal("0.00")
        for line in items:
            pid = int(line["product_id"])
            prod = Product.query.filter_by(store_id=store_id, product_id=pid, is_active=True).first()
            if not prod:
                raise LookupError(f"Product {pid} not found in active store.")
            qty = to_qty(line["ordered_qty"])
            if qty <= Decimal("0.000"):
                raise ValueError("ordered_qty must be > 0.")
            unit_cost = to_money(line.get("quoted_unit_cost", prod.cost_price if prod.cost_price is not None else prod.price))
            line_total = to_money(qty * unit_cost)
            items_sum = to_money(items_sum + line_total)
            db.session.add(
                PurchaseOrderItem(
                    store_id=store_id,
                    po_id=po.id,
                    product_id=pid,
                    ordered_qty=qty,
                    quoted_unit_cost=unit_cost,
                    line_total_inr=line_total,
                    reason_text=line.get("reason_text"),
                )
            )

        po.total_estimated_inr = to_money(items_sum + delivery_fee)
        db.session.commit()
        return po

    @staticmethod
    def transition_po_status(store_id: int, po_id: int, target_status: str, *, approver_user_id: Optional[int] = None) -> PurchaseOrder:
        po = (
            PurchaseOrder.query.filter_by(store_id=store_id, id=po_id)
            .with_for_update()
            .first()
        )
        if not po:
            raise LookupError("Purchase Order not found.")

        allowed = VALID_PO_TRANSITIONS.get(po.status, set())
        if target_status not in allowed:
            raise ValueError(f"Invalid PO transition from {po.status} to {target_status}.")

        now_utc = datetime.now(timezone.utc)
        po.status = target_status
        if target_status == "APPROVED":
            po.approved_by_user_id = approver_user_id
            po.approved_at = now_utc
        elif target_status == "DISPATCHED":
            po.dispatched_at = now_utc
        elif target_status == "RECEIVED":
            po.received_at = now_utc

        db.session.commit()
        return po

    @staticmethod
    def receive_purchase_order(
        store_id: int,
        user_id: int,
        po_id: int,
        received_lines: List[Dict[str, Any]],
        *,
        actual_delivery_days: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Phase 7 / P7-1 Atomic Closed-Loop PO Receipt:
        Locks PO, Supplier, and sorted Inventory rows in ONE ACID transaction:
          - Updates PurchaseOrderItem.received_qty & actual_unit_cost
          - Invokes StockInService.process_stock_in_in_tx() (Inventory, InventoryMovement, PriceChangeLog, MarginAlert)
          - Updates SupplierProduct.quoted_unit_cost / last_purchased_at
          - Updates Supplier EWMA reliability (ADR-C7 weighted by partial delivery fraction)
          - Transitions PO -> PARTIALLY_RECEIVED or RECEIVED
        """
        from app.services.stock_in_service import StockInService

        if not received_lines or not isinstance(received_lines, list):
            raise ValueError("received_lines must be a non-empty list.")

        try:
            po = (
                PurchaseOrder.query.filter_by(store_id=store_id, id=po_id)
                .with_for_update()
                .first()
            )
            if not po:
                raise LookupError("Purchase Order not found.")

            if po.status not in {"APPROVED", "DISPATCHED", "PARTIALLY_RECEIVED"}:
                raise ValueError(f"Cannot receive PO in status '{po.status}'. Must be APPROVED, DISPATCHED, or PARTIALLY_RECEIVED.")

            sup: Optional[Supplier] = None
            if po.supplier_id is not None:
                sup = (
                    Supplier.query.filter_by(store_id=store_id, id=po.supplier_id)
                    .with_for_update()
                    .first()
                )

            po_items_by_id = {it.id: it for it in po.items}
            stock_in_batch: List[Dict[str, Any]] = []
            price_pairs: List[Tuple[Decimal, Decimal]] = []
            batch_received_qty = Decimal("0.000")
            now_utc = datetime.now(timezone.utc)

            for raw in received_lines:
                item_id = int(raw["po_item_id"])
                po_item = po_items_by_id.get(item_id)
                if not po_item:
                    raise ValueError(f"PO item {item_id} does not belong to PO {po.id}.")

                rec_qty = to_qty(raw["received_qty"])
                if rec_qty <= Decimal("0.000"):
                    raise ValueError("received_qty must be > 0.")

                new_cum = to_qty(to_qty(po_item.received_qty) + rec_qty)
                if new_cum > to_qty(po_item.ordered_qty):
                    raise ValueError(
                        f"received_qty ({new_cum}) exceeds ordered_qty ({po_item.ordered_qty}) for item {item_id}."
                    )

                actual_cost = (
                    to_money(raw["actual_unit_cost"])
                    if raw.get("actual_unit_cost") is not None
                    else to_money(po_item.quoted_unit_cost)
                )
                if actual_cost <= Decimal("0.00"):
                    raise ValueError("actual_unit_cost must be > 0.")

                po_item.received_qty = new_cum
                po_item.actual_unit_cost = actual_cost
                batch_received_qty = to_qty(batch_received_qty + rec_qty)
                price_pairs.append((to_money(po_item.quoted_unit_cost), actual_cost))

                stock_in_batch.append(
                    {
                        "product_id": po_item.product_id,
                        "quantity": rec_qty,
                        "unit_cost_price": actual_cost,
                        "supplier_name": sup.name if sup else "PO Receive",
                        "reason": f"PO Receive {po.po_number}",
                    }
                )

                if sup is not None:
                    sp_link = SupplierProduct.query.filter_by(
                        store_id=store_id,
                        supplier_id=sup.id,
                        product_id=po_item.product_id,
                    ).first()
                    if sp_link is not None:
                        sp_link.last_purchased_at = now_utc
                        if to_money(sp_link.quoted_unit_cost) != actual_cost:
                            sp_link.quoted_unit_cost = actual_cost

            stock_res = StockInService.process_stock_in_in_tx(
                store_id,
                user_id,
                stock_in_batch,
                source="po_receive",
            )

            all_received = all(to_qty(it.received_qty) >= to_qty(it.ordered_qty) for it in po.items)
            po.status = "RECEIVED" if all_received else "PARTIALLY_RECEIVED"
            if all_received:
                po.received_at = now_utc

            po.total_received_inr = to_money(
                sum(
                    (
                        to_qty(it.received_qty) * to_money(it.actual_unit_cost if it.actual_unit_cost is not None else it.quoted_unit_cost)
                        for it in po.items
                    ),
                    Decimal("0.00"),
                )
            )

            sup_scores = None
            if sup is not None:
                total_ord = sum((to_qty(it.ordered_qty) for it in po.items), Decimal("0.000"))
                total_rec_now = sum((to_qty(it.received_qty) for it in po.items), Decimal("0.000"))
                ref_start = po.dispatched_at or po.approved_at or po.created_at or now_utc
                if ref_start.tzinfo is None:
                    ref_start = ref_start.replace(tzinfo=timezone.utc)
                elapsed_days = actual_delivery_days if actual_delivery_days is not None else max(0, (now_utc - ref_start).days)
                batch_frac = (
                    min(Decimal("1.00"), (batch_received_qty / total_ord).quantize(Decimal("0.0001")))
                    if total_ord > Decimal("0.000")
                    else Decimal("1.00")
                )
                sup_scores = apply_supplier_reliability_update(
                    sup,
                    actual_days=elapsed_days,
                    promised_days=int(sup.default_lead_time_days or 2),
                    total_ordered_qty=total_ord,
                    total_received_qty=total_rec_now if all_received else batch_received_qty,
                    price_pairs=price_pairs,
                    received_fraction=batch_frac,
                    completed_order=all_received,
                )

            db.session.commit()
            return {
                "order": po.to_dict(),
                "movements": stock_res["movements"],
                "margin_alerts": stock_res["margin_alerts"],
                "supplier": sup.to_dict() if sup else None,
                "reliability_update": sup_scores,
            }
        except Exception:
            db.session.rollback()
            raise
