from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from werkzeug.security import generate_password_hash

from app import create_app
from app.extensions import db
from app.models import Inventory, LostSale, Product, Store, User


@pytest.fixture
def app():
    app_obj = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    with app_obj.app_context():
        db.create_all()
        yield app_obj
        db.session.remove()
        db.drop_all()


def test_adoption_metrics_store_scoped_and_owner_only(app):
    client = app.test_client()
    client.post(
        "/api/v1/auth/register_owner",
        json={"store_name": "Adoption Store", "name": "Owner", "phone": "9222333444", "password": "pass"},
    )
    p = Product(store_id=1, name="Sugar 1kg", normalized_name="sugar 1kg", unit="kg", price=Decimal("45.00"), cost_price=Decimal("40.00"))
    db.session.add(p)
    db.session.flush()
    db.session.add(Inventory(product_id=p.product_id, quantity_on_hand=Decimal("5.000"), low_stock_threshold=Decimal("2.000")))

    helper = User(store_id=1, name="Helper A", phone="9222333555", password_hash=generate_password_hash("pass"), role="helper")
    store_b = Store(name="Isolation Store B")
    db.session.add_all([helper, store_b])
    db.session.flush()
    db.session.add(LostSale(store_id=store_b.store_id, raw_spoken_name="Store B item", requested_qty=Decimal("1"), estimated_lost_revenue=Decimal("0"), reported_by_user_id=1))
    db.session.commit()

    # Log 2 stock-ins and 1 lost-sale (voice) in Store 1
    assert client.post(
        "/api/v1/inventory/stock-in",
        json={"items": [{"product_id": p.product_id, "quantity": "5", "unit_cost_price": "40"}], "source": "touch"},
        headers={"X-Idempotency-Key": str(uuid.uuid4())},
    ).status_code == 201
    assert client.post(
        "/api/v1/inventory/stock-in",
        json={"items": [{"product_id": p.product_id, "quantity": "3", "unit_cost_price": "41"}], "source": "voice"},
        headers={"X-Idempotency-Key": str(uuid.uuid4())},
    ).status_code == 201
    assert client.post(
        "/api/v1/inventory/lost-sale",
        json={"raw_spoken_name": "Butter", "requested_qty": "1", "source": "voice"},
    ).status_code == 201

    res = client.get("/api/v1/inventory/adoption-metrics?days=7")
    assert res.status_code == 200
    body = res.get_json()
    assert body["success"] is True
    data = body["data"]
    assert data["stock_ins_7d"] == 2
    assert data["lost_sales_7d"] == 1
    assert Decimal(str(data["daily_avg_stock_ins"])) == Decimal("0.29")
    assert Decimal(str(data["daily_avg_lost_sales"])) == Decimal("0.14")
    assert Decimal(str(data["voice_pct"])) > Decimal("0.00")

    # HELPER gets 403
    h_client = app.test_client()
    assert h_client.post("/api/v1/auth/login", json={"phone": "9222333555", "password": "pass"}).status_code == 200
    assert h_client.get("/api/v1/inventory/adoption-metrics").status_code == 403
