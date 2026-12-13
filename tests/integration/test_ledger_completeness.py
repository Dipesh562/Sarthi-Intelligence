from __future__ import annotations

import uuid
from decimal import Decimal

import pytest

from app import create_app
from app.extensions import db
from app.models import InventoryMovement, PriceChangeLog, Product
from app.services.inventory_engine import InventoryEngine
from app.services.reconciliation_service import reconcile_store_inventory


@pytest.fixture
def app():
    app_obj = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    with app_obj.app_context():
        db.create_all()
        yield app_obj
        db.session.remove()
        db.drop_all()


def test_patch_product_logs_price_change_and_all_stock_paths_reconcile(app):
    client = app.test_client()
    client.post(
        "/api/v1/auth/register_owner",
        json={"store_name": "Audit Store", "name": "Owner", "phone": "9333444555", "password": "pass"},
    )

    # 1. Create product with opening stock -> movement written
    res_p = client.post(
        "/api/v1/products",
        json={"name": "Dal 1kg", "unit": "kg", "price": "120.00", "cost_price": "100.00", "quantity_on_hand": "10.000"},
    )
    assert res_p.status_code == 201
    pid = res_p.get_json()["product"]["product_id"]

    # 2. PATCH product selling & cost price -> writes PriceChangeLog rows for both
    res_patch = client.patch(
        f"/api/v1/products/{pid}",
        json={"price": "130.00", "cost_price": "108.00"},
    )
    assert res_patch.status_code == 200
    logs = PriceChangeLog.query.filter_by(store_id=1, product_id=pid).order_by(PriceChangeLog.id.asc()).all()
    assert len(logs) == 2
    assert logs[0].change_type == "SELLING"
    assert logs[0].old_price == Decimal("120.00")
    assert logs[0].new_price == Decimal("130.00")
    assert logs[1].change_type == "COST"
    assert logs[1].cost_price_old == Decimal("100.00")
    assert logs[1].cost_price_new == Decimal("108.00")

    # 3. Stock-In + Adjust + Sale -> every movement carries store_id & ledger reconciles 100%
    assert client.post(
        "/api/v1/inventory/stock-in",
        json={"items": [{"product_id": pid, "quantity": "15.000", "unit_cost_price": "112.00"}]},
        headers={"X-Idempotency-Key": str(uuid.uuid4())},
    ).status_code == 201

    InventoryEngine.adjust_stock(1, pid, 1, "-2.500", "Damaged bag")

    d_res = client.post("/api/v1/billing/create", json={"items": [{"product_id": pid, "quantity": "4.000"}]})
    draft_id = d_res.get_json()["draft_bill_id"]
    c_res = client.post(
        "/api/v1/billing/confirm",
        json={"draft_bill_id": draft_id, "payment_status": "paid"},
        headers={"X-Idempotency-Key": str(uuid.uuid4())},
    )
    assert c_res.status_code == 200

    movs = InventoryMovement.query.filter_by(store_id=1, product_id=pid).all()
    assert {m.movement_type for m in movs} == {"STOCK_IN", "ADJUSTMENT", "SALE"}
    assert all(m.store_id == 1 for m in movs)

    report = reconcile_store_inventory(1)
    assert report["is_reconciled"] is True
    assert report["discrepancies"] == []
