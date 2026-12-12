from __future__ import annotations

from decimal import Decimal
from typing import Any, Dict, List

from sqlalchemy import func

from app.extensions import db
from app.models import Inventory, InventoryMovement, Product, Store
from app.utils.decimal_math import to_qty


def reconcile_store_inventory(store_id: int) -> Dict[str, Any]:
    """
    Verify that SUM(inventory_movements.quantity) equals inventory.quantity_on_hand
    for every active product in the given store using exact Decimal arithmetic.
    """
    rows = (
        db.session.query(Product, Inventory)
        .join(Inventory, Product.product_id == Inventory.product_id)
        .filter(Product.store_id == store_id, Product.is_active == True)
        .all()
    )

    movement_sums = dict(
        db.session.query(
            InventoryMovement.product_id,
            func.coalesce(func.sum(InventoryMovement.quantity), 0),
        )
        .filter(InventoryMovement.store_id == store_id)
        .group_by(InventoryMovement.product_id)
        .all()
    )

    discrepancies: List[Dict[str, Any]] = []
    for prod, inv in rows:
        on_hand = to_qty(inv.quantity_on_hand)
        ledger_sum = to_qty(movement_sums.get(prod.product_id, Decimal("0")), default=to_qty(0))
        delta = to_qty(on_hand - ledger_sum)
        if delta != Decimal("0.000"):
            discrepancies.append(
                {
                    "product_id": prod.product_id,
                    "name": prod.name,
                    "quantity_on_hand": on_hand,
                    "sum_movements": ledger_sum,
                    "delta": delta,
                }
            )

    return {
        "store_id": store_id,
        "checked_products": len(rows),
        "discrepancies": discrepancies,
        "is_reconciled": len(discrepancies) == 0,
    }


def reconcile_all_stores() -> List[Dict[str, Any]]:
    stores = Store.query.filter_by(is_active=True).all()
    return [reconcile_store_inventory(s.store_id) for s in stores]
