from __future__ import annotations

import ast
import uuid
from decimal import Decimal
from pathlib import Path

import pytest
from werkzeug.security import generate_password_hash

from app import create_app
from app.extensions import db
from app.models import Inventory, LostSale, Product, Store, User
from app.services.chat_tools import ToolRouter


@pytest.fixture
def app():
    app_obj = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    with app_obj.app_context():
        db.create_all()
        yield app_obj
        db.session.remove()
        db.drop_all()


def test_no_float_in_lost_sale_service():
    tree = ast.parse(Path("app/services/lost_sale_service.py").read_text(encoding="utf-8"))
    float_calls = [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "float"
    ]
    assert float_calls == []


def test_lost_sale_matched_unmatched_helper_and_voice_intent(app):
    client = app.test_client()
    client.post(
        "/api/v1/auth/register_owner",
        json={"store_name": "Nahi Tha Store", "name": "Owner", "phone": "9111222333", "password": "pass"},
    )
    prod = Product(store_id=1, name="Parle-G Biscuit 100g", normalized_name="parle g biscuit 100g", unit="packet", price=Decimal("10.00"), is_active=True)
    db.session.add(prod)
    db.session.flush()
    db.session.add(Inventory(product_id=prod.product_id, quantity_on_hand=Decimal("0.000"), low_stock_threshold=Decimal("5.000")))

    helper = User(store_id=1, name="Helper N", phone="9111222444", password_hash=generate_password_hash("pass"), role="helper")
    store_b = Store(name="Other Store")
    db.session.add_all([helper, store_b])
    db.session.flush()
    p_other = Product(store_id=store_b.store_id, name="Store B Item", normalized_name="store b item", unit="pc", price=Decimal("25.00"))
    db.session.add(p_other)
    db.session.commit()

    # 1. Matched product lost sale computes estimated_lost_revenue in Decimal (idempotent)
    idem = str(uuid.uuid4())
    res1 = client.post(
        "/api/v1/inventory/lost-sale",
        json={"raw_spoken_name": "parle g biscuit", "requested_qty": "3.000", "source": "touch"},
        headers={"X-Idempotency-Key": idem},
    )
    assert res1.status_code == 201
    d1 = res1.get_json()["data"]
    assert d1["product_id"] == prod.product_id
    assert Decimal(str(d1["estimated_lost_revenue"])) == Decimal("30.00")

    # Replay with same idempotency key does NOT insert a 2nd LostSale row
    res1_rep = client.post(
        "/api/v1/inventory/lost-sale",
        json={"raw_spoken_name": "parle g biscuit", "requested_qty": "3.000", "source": "touch"},
        headers={"X-Idempotency-Key": idem},
    )
    assert res1_rep.status_code == 201
    assert LostSale.query.filter_by(store_id=1).count() == 1

    # 2. Voice intent "Hide and Seek maanga, nahi tha" logs uncatalogued LostSale (product_id=None)
    res_voice = client.post(
        "/api/v1/voice/process_bill",
        json={"transcript": "Hide and Seek maanga, nahi tha"},
    )
    assert res_voice.status_code == 201
    v_body = res_voice.get_json()
    assert v_body["status"] == "lost_sale_logged"
    assert v_body["lost_sales"][0]["product_id"] is None
    assert "hide and seek" in v_body["lost_sales"][0]["raw_spoken_name"].lower()
    assert Decimal(str(v_body["lost_sales"][0]["estimated_lost_revenue"])) == Decimal("0.00")

    # 3. HELPER is allowed to log Nahi Tha via REST & ToolRouter
    h_client = app.test_client()
    assert h_client.post("/api/v1/auth/login", json={"phone": "9111222444", "password": "pass"}).status_code == 200
    h_res = h_client.post(
        "/api/v1/inventory/lost-sale",
        json={"raw_spoken_name": "Amul Kool", "requested_qty": "2"},
    )
    assert h_res.status_code == 201
    ToolRouter.check_role("tool_log_lost_sale", {}, "helper")

    # 4. Cross-store product_id -> 404; qty <= 0 -> 422
    assert client.post("/api/v1/inventory/lost-sale", json={"product_id": p_other.product_id, "requested_qty": "1"}).status_code == 404
    assert client.post("/api/v1/inventory/lost-sale", json={"raw_spoken_name": "Milk", "requested_qty": "0"}).status_code == 422

    # 5. UI contains 1-tap quick Nahi Tha and Maal Aaya buttons
    html = Path("app/templates/index.html").read_text(encoding="utf-8")
    assert "btn-quick-nahi-tha" in html
    assert "btn-quick-maal-aaya" in html
    assert "openQuickNahiThaPrompt()" in html
