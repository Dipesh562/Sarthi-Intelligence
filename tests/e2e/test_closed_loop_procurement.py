from __future__ import annotations

from decimal import Decimal
from unittest.mock import patch

import pytest

from app import create_app
from app.extensions import db
from app.models import (
    Inventory,
    InventoryMovement,
    MarginAlert,
    PriceChangeLog,
    Product,
    PurchaseOrder,
    Supplier,
    SupplierProduct,
    User,
)
from app.services.forecast_engine import get_incoming_po_qty
from app.services.reconciliation_service import reconcile_store_inventory
from app.services.supplier_engine import SupplierEngine


@pytest.fixture
def app():
    app_obj = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    with app_obj.app_context():
        db.create_all()
        yield app_obj
        db.session.remove()
        db.drop_all()


def test_atomic_po_receiving_partial_full_margin_ewma_and_rollback(app):
    client = app.test_client()
    client.post(
        "/api/v1/auth/register_owner",
        json={"store_name": "Closed Loop Store", "name": "Owner", "phone": "9944000111", "password": "pass"},
    )
    owner = User.query.filter_by(phone="9944000111").one()

    p = Product(store_id=1, name="Fortune Oil 1L", normalized_name="fortune oil 1l", unit="pouch", price=Decimal("140.00"), cost_price=Decimal("120.00"))
    sup = Supplier(store_id=1, name="Metro Foods", phone_whatsapp="9876543210", default_lead_time_days=2)
    db.session.add_all([p, sup])
    db.session.flush()
    db.session.add(Inventory(product_id=p.product_id, quantity_on_hand=Decimal("10.000"), low_stock_threshold=Decimal("5.000")))
    db.session.add(InventoryMovement(store_id=1, product_id=p.product_id, movement_type="STOCK_IN", quantity=Decimal("10.000"), previous_stock=Decimal("0.000"), new_stock=Decimal("10.000"), unit_cost_price=Decimal("120.00")))
    db.session.add(SupplierProduct(store_id=1, supplier_id=sup.id, product_id=p.product_id, quoted_unit_cost=Decimal("120.00"), moq_qty=Decimal("5.000"), pack_size_multiple=Decimal("5.000"), lead_time_days=2))
    db.session.commit()

    # Create & approve PO for 10 units
    po = SupplierEngine.create_draft_po(
        1,
        owner.user_id,
        supplier_id=sup.id,
        items=[{"product_id": p.product_id, "ordered_qty": "10.000", "quoted_unit_cost": "120.00"}],
    )
    SupplierEngine.transition_po_status(1, po.id, "APPROVED", approver_user_id=owner.user_id)
    assert get_incoming_po_qty(1, p.product_id) == Decimal("10.000")

    po_item_id = po.items[0].id

    # Mid-transaction failure must roll back ALL mutations atomically
    with patch("app.services.supplier_engine.apply_supplier_reliability_update", side_effect=RuntimeError("Injected mid-tx crash")):
        with pytest.raises(RuntimeError):
            SupplierEngine.receive_purchase_order(
                1,
                owner.user_id,
                po.id,
                [{"po_item_id": po_item_id, "received_qty": "6.000", "actual_unit_cost": "135.00"}],
            )
    assert PurchaseOrder.query.get(po.id).status == "APPROVED"
    assert Inventory.query.filter_by(product_id=p.product_id).one().quantity_on_hand == Decimal("10.000")
    assert MarginAlert.query.count() == 0
    assert InventoryMovement.query.filter_by(store_id=1).count() == 1

    # Partial receipt (6/10) with cost hike -> MarginAlert + PriceChangeLog + incoming_po_qty drops to 4.000
    r1 = client.post(
        f"/api/v1/procurement/orders/{po.id}/receive",
        json={"received_lines": [{"po_item_id": po_item_id, "received_qty": "6.000", "actual_unit_cost": "135.00"}], "actual_delivery_days": 2},
        headers={"X-Idempotency-Key": "rcv-part-1"},
    )
    assert r1.status_code == 200
    d1 = r1.get_json()["data"]
    assert d1["order"]["status"] == "PARTIALLY_RECEIVED"
    assert len(d1["margin_alerts"]) == 1
    assert Inventory.query.filter_by(product_id=p.product_id).one().quantity_on_hand == Decimal("16.000")
    assert Product.query.get(p.product_id).price == Decimal("140.00")  # selling price never auto-mutated (R-2)
    assert get_incoming_po_qty(1, p.product_id) == Decimal("4.000")

    # Idempotent replay returns cached result without doubling stock
    r1_dup = client.post(
        f"/api/v1/procurement/orders/{po.id}/receive",
        json={"received_lines": [{"po_item_id": po_item_id, "received_qty": "6.000", "actual_unit_cost": "135.00"}], "actual_delivery_days": 2},
        headers={"X-Idempotency-Key": "rcv-part-1"},
    )
    assert r1_dup.status_code == 200
    assert r1_dup.headers.get("X-Idempotency-Replay") == "true"
    assert Inventory.query.filter_by(product_id=p.product_id).one().quantity_on_hand == Decimal("16.000")

    # Remaining receipt (4/10) completes PO -> RECEIVED & incoming_po_qty == 0.000
    r2 = client.post(
        f"/api/v1/procurement/orders/{po.id}/receive",
        json={"received_lines": [{"po_item_id": po_item_id, "received_qty": "4.000", "actual_unit_cost": "135.00"}], "actual_delivery_days": 4},
        headers={"X-Idempotency-Key": "rcv-part-2"},
    )
    assert r2.status_code == 200
    d2 = r2.get_json()["data"]
    assert d2["order"]["status"] == "RECEIVED"
    assert get_incoming_po_qty(1, p.product_id) == Decimal("0.000")
    assert Supplier.query.get(sup.id).total_orders_completed == 1
    assert SupplierProduct.query.filter_by(supplier_id=sup.id, product_id=p.product_id).one().quoted_unit_cost == Decimal("135.00")
    assert PriceChangeLog.query.filter_by(product_id=p.product_id, change_type="COST").count() >= 1
    assert reconcile_store_inventory(1)["is_reconciled"] is True
