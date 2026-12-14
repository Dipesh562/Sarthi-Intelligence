from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, ROUND_CEILING
from typing import Any, Dict, List, Optional

from config import Config
from app.extensions import db
from app.models import Inventory, InventoryMovement, MarginAlert, PriceChangeLog, Product
from app.utils.decimal_math import money_str, to_money, to_qty


class StockInService:
    """
    Atomic "Maal Aaya" stock-in engine (Phase 2 / P2-1):
    - Pure Decimal arithmetic (R-1)
    - Deterministic ascending product_id locking with_for_update (R-7)
    - Signed InventoryMovement (STOCK_IN) with unit_cost_price & supplier_name
    - PriceChangeLog (COST) when unit_cost_price changes
    - Margin Guard alert when gross margin drops >= 2.0pp or new_cost >= selling_price;
      never auto-mutates selling price (R-2)
    """

    @staticmethod
    def build_draft(
        store_id: int,
        items: List[Dict[str, Any]],
        supplier_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Builds a non-mutating confirmable DRAFT Stock-In preview (R-2)."""
        draft_lines = []
        for idx, raw in enumerate(items or []):
            pid = raw.get("product_id")
            qty = to_qty(raw.get("quantity", 0))
            cp = to_money(raw["unit_cost_price"]) if raw.get("unit_cost_price") is not None else None
            prod = Product.query.filter_by(product_id=pid, store_id=store_id, is_active=True).first() if pid else None
            draft_lines.append(
                {
                    "line_no": idx + 1,
                    "product_id": prod.product_id if prod else None,
                    "product_name": prod.name if prod else (raw.get("product_name") or ""),
                    "unit": prod.unit if prod else raw.get("unit", "pc"),
                    "quantity": qty,
                    "unit_cost_price": cp,
                    "supplier_name": raw.get("supplier_name") or supplier_name,
                    "current_selling_price": to_money(prod.price) if prod else None,
                    "current_cost_price": to_money(prod.cost_price) if (prod and prod.cost_price is not None) else None,
                }
            )
        return {
            "status": "DRAFT",
            "requires_owner_confirmation": True,
            "supplier_name": supplier_name,
            "items": draft_lines,
        }

    @staticmethod
    def process_stock_in(
        store_id: int,
        user_id: int,
        items: List[Dict[str, Any]],
        *,
        source: str = "touch",
        commit: bool = True,
    ) -> Dict[str, Any]:
        if not items or not isinstance(items, list):
            raise ValueError("EMPTY_ITEM_LIST")

        normalized_items: List[Dict[str, Any]] = []
        for raw in items:
            pid = raw.get("product_id")
            if pid is None:
                raise ValueError("PRODUCT_ID_REQUIRED")
            try:
                pid_int = int(pid)
            except (TypeError, ValueError) as err:
                raise ValueError("INVALID_PRODUCT_ID") from err

            qty_dec = to_qty(raw.get("quantity"))
            if qty_dec <= Decimal("0.000"):
                raise ValueError("INVALID_QUANTITY")

            cp_raw = raw.get("unit_cost_price")
            cp_dec: Optional[Decimal] = None
            if cp_raw is not None and str(cp_raw).strip() != "":
                cp_dec = to_money(cp_raw)
                if cp_dec <= Decimal("0.00"):
                    raise ValueError("INVALID_COST_PRICE")

            sup_name = (raw.get("supplier_name") or "").strip()[:128] or None
            reason = (raw.get("reason") or "Maal Aaya stock-in").strip()[:255]
            normalized_items.append(
                {
                    "product_id": pid_int,
                    "quantity": qty_dec,
                    "unit_cost_price": cp_dec,
                    "supplier_name": sup_name,
                    "reason": reason,
                }
            )

        # Deterministic sorted lock ordering across multi-item stock-in batches (R-7)
        sorted_pids = sorted({it["product_id"] for it in normalized_items})
        products_map = {
            p.product_id: p
            for p in Product.query.filter(
                Product.store_id == store_id,
                Product.product_id.in_(sorted_pids),
                Product.is_active == True,
            ).all()
        }
        for pid in sorted_pids:
            if pid not in products_map:
                raise ValueError(f"PRODUCT_NOT_FOUND:{pid}")

        inv_rows = {
            inv.product_id: inv
            for inv in Inventory.query.filter(Inventory.product_id.in_(sorted_pids))
            .order_by(Inventory.product_id.asc())
            .with_for_update()
            .all()
        }

        movements_out = []
        margin_alerts_out = []
        margin_guard_enabled = bool(getattr(Config, "ENABLE_MARGIN_GUARD", True))
        now = datetime.now(timezone.utc)

        for it in normalized_items:
            pid = it["product_id"]
            product = products_map[pid]
            inv = inv_rows.get(pid)
            if inv is None:
                inv = Inventory(product_id=pid, quantity_on_hand=Decimal("0.000"), low_stock_threshold=Decimal("0.000"))
                db.session.add(inv)
                db.session.flush()
                inv_rows[pid] = inv

            prev_stock = to_qty(inv.quantity_on_hand)
            new_stock = to_qty(prev_stock + it["quantity"])
            inv.quantity_on_hand = new_stock

            mov = InventoryMovement(
                store_id=store_id,
                product_id=pid,
                movement_type="STOCK_IN",
                quantity=it["quantity"],
                previous_stock=prev_stock,
                new_stock=new_stock,
                unit_cost_price=it["unit_cost_price"],
                supplier_name=it["supplier_name"],
                source=source,
                reason=it["reason"],
                created_at=now,
            )
            db.session.add(mov)
            db.session.flush()

            new_cp = it["unit_cost_price"]
            if new_cp is not None:
                old_cp = to_money(product.cost_price) if product.cost_price is not None else None
                if old_cp is None or old_cp != new_cp:
                    db.session.add(
                        PriceChangeLog(
                            store_id=store_id,
                            product_id=pid,
                            old_price=old_cp if old_cp is not None else Decimal("0.00"),
                            new_price=new_cp,
                            change_type="COST",
                            cost_price_old=old_cp,
                            cost_price_new=new_cp,
                            changed_by_user_id=user_id,
                            created_at=now,
                        )
                    )

                # Margin Guard check before mutating product.cost_price (selling price NEVER auto-changes)
                sp = to_money(product.price)
                if margin_guard_enabled and sp > Decimal("0.00"):
                    new_margin_pct = (((sp - new_cp) / sp) * Decimal("100")).quantize(Decimal("0.01"))
                    old_margin_pct: Optional[Decimal] = None
                    triggered = new_cp >= sp

                    if old_cp is not None and old_cp > Decimal("0.00"):
                        old_margin_pct = (((sp - old_cp) / sp) * Decimal("100")).quantize(Decimal("0.01"))
                        if (old_margin_pct - new_margin_pct) >= Decimal("2.00"):
                            triggered = True

                    if triggered:
                        target_ratio = (
                            (sp - old_cp) / sp
                            if (old_cp is not None and old_cp > Decimal("0.00") and old_cp < sp)
                            else Decimal("0.10")
                        )
                        denom = Decimal("1.00") - target_ratio
                        if denom <= Decimal("0.00"):
                            denom = Decimal("0.90")
                        suggested_sp = to_money((new_cp / denom).quantize(Decimal("1"), rounding=ROUND_CEILING))
                        if suggested_sp <= new_cp:
                            suggested_sp = to_money((new_cp * Decimal("1.10")).quantize(Decimal("1"), rounding=ROUND_CEILING))

                        alert = MarginAlert(
                            store_id=store_id,
                            product_id=pid,
                            old_cost_price=old_cp,
                            new_cost_price=new_cp,
                            selling_price=sp,
                            old_margin_pct=old_margin_pct,
                            new_margin_pct=new_margin_pct,
                            suggested_selling_price=suggested_sp,
                            status="OPEN",
                            created_at=now,
                        )
                        db.session.add(alert)
                        db.session.flush()
                        alert_dict = alert.to_dict()
                        alert_dict["product_name"] = product.name
                        alert_dict["message"] = (
                            f"{product.name}: new cost ₹{money_str(new_cp)} reduces margin to "
                            f"{new_margin_pct}% (selling price ₹{money_str(sp)}; suggested ₹{money_str(suggested_sp)})."
                        )
                        margin_alerts_out.append(alert_dict)

                product.cost_price = new_cp

            movements_out.append(
                {
                    "movement_id": mov.movement_id,
                    "product_id": pid,
                    "product_name": product.name,
                    "movement_type": mov.movement_type,
                    "quantity": mov.quantity,
                    "previous_stock": mov.previous_stock,
                    "new_stock": mov.new_stock,
                    "unit_cost_price": mov.unit_cost_price,
                    "supplier_name": mov.supplier_name,
                    "source": mov.source,
                }
            )

        if commit:
            db.session.commit()

        return {
            "movements": movements_out,
            "margin_alerts": margin_alerts_out,
        }

    @staticmethod
    def process_stock_in_in_tx(
        store_id: int,
        user_id: int,
        items: List[Dict[str, Any]],
        *,
        source: str = "po_receive",
    ) -> Dict[str, Any]:
        """Executes StockInService inside the caller's active ACID transaction (never commits)."""
        return StockInService.process_stock_in(
            store_id,
            user_id,
            items,
            source=source,
            commit=False,
        )
