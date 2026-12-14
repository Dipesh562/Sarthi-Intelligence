from __future__ import annotations

import uuid
from decimal import Decimal
from pathlib import Path

import pytest

from app import create_app
from app.extensions import db
from app.models import Inventory, Product


@pytest.fixture
def app():
    app_obj = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    with app_obj.app_context():
        db.create_all()
        yield app_obj
        db.session.remove()
        db.drop_all()


def test_offline_sw_shell_and_idempotent_confirm_replay_and_stock_conflict(app):
    client = app.test_client()
    client.post(
        "/api/v1/auth/register_owner",
        json={"store_name": "Offline Store", "name": "Owner", "phone": "9988000111", "password": "pass"},
    )

    # 1. Static sw.js served with offline_queue.js precache
    sw_resp = client.get("/sw.js")
    assert sw_resp.status_code == 200
    sw_body = sw_resp.get_data(as_text=True)
    assert "vyapar-saarthi-shell-v2" in sw_body
    assert "/static/js/offline_queue.js" in sw_body

    # 2. Seed stock & create two drafts
    p = Product(store_id=1, name="Offline Oil 1L", normalized_name="offline oil 1l", unit="pouch", price=Decimal("130.00"), cost_price=Decimal("110.00"))
    db.session.add(p)
    db.session.flush()
    db.session.add(Inventory(product_id=p.product_id, quantity_on_hand=Decimal("5.000"), low_stock_threshold=Decimal("2.000")))
    db.session.commit()

    d1 = client.post("/api/v1/billing/create", json={"items": [{"product_id": p.product_id, "quantity": "3.000"}]}).get_json()["draft_bill_id"]
    d2 = client.post("/api/v1/billing/create", json={"items": [{"product_id": p.product_id, "quantity": "4.000"}]}).get_json()["draft_bill_id"]

    # Replay draft 1 with client UUID X-Idempotency-Key -> commits once; duplicate replay returns cached response
    key1 = str(uuid.uuid4())
    r1 = client.post("/api/v1/billing/confirm", json={"draft_bill_id": d1, "payment_status": "paid"}, headers={"X-Idempotency-Key": key1})
    assert r1.status_code == 200

    r1_dup = client.post("/api/v1/billing/confirm", json={"draft_bill_id": d1, "payment_status": "paid"}, headers={"X-Idempotency-Key": key1})
    assert r1_dup.status_code == 200
    assert r1_dup.headers.get("X-Idempotency-Replay") == "true"
    assert Inventory.query.filter_by(product_id=p.product_id).one().quantity_on_hand == Decimal("2.000")

    # Draft 2 needs 4 units when only 2 left -> returns 409 conflict (triggers NEEDS_REVIEW on client)
    key2 = str(uuid.uuid4())
    r2 = client.post("/api/v1/billing/confirm", json={"draft_bill_id": d2, "payment_status": "paid"}, headers={"X-Idempotency-Key": key2})
    assert r2.status_code in (400, 409, 422)
    assert Inventory.query.filter_by(product_id=p.product_id).one().quantity_on_hand == Decimal("2.000")

    # HTML includes offline_queue.js, NEEDS_REVIEW banner, and clearQueue()
    html = Path("app/templates/index.html").read_text(encoding="utf-8")
    assert "/static/js/offline_queue.js" in html
    assert "offline-queue-banner" in html
    assert "OfflineMutationQueue.clearQueue()" in html
