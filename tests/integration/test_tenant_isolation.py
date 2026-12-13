from __future__ import annotations

import uuid

import pytest
from flask import g, jsonify

from app import create_app
from app.extensions import db
from app.middleware.tenant_auth import tenant_required
from app.models import Store, User


@pytest.fixture
def tenant_app():
    app_obj = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})

    @app_obj.route("/_test/tenant_probe", methods=["POST"])
    @tenant_required("owner", "helper")
    def _tenant_probe():
        return jsonify({"store_id": g.current_store_id, "role": g.current_user_role}), 200

    with app_obj.app_context():
        db.create_all()

    yield app_obj

    with app_obj.app_context():
        db.session.remove()
        db.drop_all()


def _register_and_seed(app_obj, client, phone, store_name, prod_name, cust_name):
    client.post(
        "/api/v1/auth/register_owner",
        json={"store_name": store_name, "name": "Owner", "phone": phone, "password": "pass"},
    )
    prod = client.post(
        "/api/v1/products",
        json={
            "name": prod_name,
            "unit": "packet",
            "price": "30.00",
            "cost_price": "20.00",
            "quantity_on_hand": "2",
            "low_stock_threshold": "5",
        },
    ).get_json()["product"]
    cust = client.post(
        "/api/v1/customers",
        json={"name": cust_name, "phone": "9000011111"},
    ).get_json()["customer"]
    draft = client.post(
        "/api/v1/billing/create",
        json={"customer_id": cust["customer_id"], "items": [{"product_id": prod["product_id"], "quantity": 1}]},
    ).get_json()
    client.post(
        "/api/v1/billing/confirm",
        json={"draft_bill_id": draft["draft_bill_id"], "payment_status": "udhaar", "customer_id": cust["customer_id"]},
        headers={"X-Idempotency-Key": str(uuid.uuid4())},
    )
    return prod, cust


def test_cross_store_isolation_and_spoofed_store_id_ignored(tenant_app):
    client_a = tenant_app.test_client()
    client_b = tenant_app.test_client()

    prod_a, cust_a = _register_and_seed(tenant_app, client_a, "9111100001", "Store A", "Item A", "Cust A")
    prod_b, cust_b = _register_and_seed(tenant_app, client_b, "9222200002", "Store B", "Item B", "Cust B")

    # Spoofed store_id in body or query parameter must NEVER override g.current_store_id
    probe = client_a.post("/_test/tenant_probe?store_id=2", json={"store_id": 2})
    assert probe.status_code == 200
    assert probe.get_json()["store_id"] == 1

    # Store A cannot view Store B products, inventory history, or customer khata
    assert client_a.get(f"/api/v1/inventory/{prod_b['product_id']}/history").status_code == 404
    assert client_a.get(f"/api/v1/customers/{cust_b['customer_id']}/khata").status_code == 404
    assert (
        client_a.post(
            "/api/v1/payments",
            json={"customer_id": cust_b["customer_id"], "amount": 5},
            headers={"X-Idempotency-Key": str(uuid.uuid4())},
        ).status_code
        == 404
    )
    a_prod_ids = {p["product_id"] for p in client_a.get("/api/v1/products").get_json()}
    assert prod_b["product_id"] not in a_prod_ids


def test_deactivated_store_enforced_in_accessible_stores_and_sessions(tenant_app):
    c = tenant_app.test_client()
    c.post(
        "/api/v1/auth/register_owner",
        json={"store_name": "Primary Store", "name": "Owner", "phone": "9333300003", "password": "pass"},
    )
    res_add = c.post("/api/v1/auth/add_store", json={"store_name": "Second Store"})
    assert res_add.status_code == 201
    second_id = res_add.get_json()["store"]["store_id"]

    # Soft-delete second store (while it is active in session)
    res_del = c.delete(f"/api/v1/stores/{second_id}")
    assert res_del.status_code == 200

    # Stale session falls back to active Store 1 automatically, and Store 2 vanishes from /my_stores
    res_me = c.get("/api/v1/auth/me")
    assert res_me.status_code == 200
    assert res_me.get_json()["user"]["active_store_id"] == 1
    res_my = c.get("/api/v1/auth/my_stores")
    assert res_my.status_code == 200
    assert [s["store_id"] for s in res_my.get_json()["owned_stores"]] == [1]

    # Deactivate remaining Store 1 -> API calls are blocked with 403 STORE_INACTIVE
    with tenant_app.app_context():
        s1 = db.session.get(Store, 1)
        s1.is_active = False
        db.session.commit()

    blocked = c.get("/api/v1/products")
    assert blocked.status_code == 403
    assert blocked.get_json()["error"]["code"] == "STORE_INACTIVE"


def test_rest_rbac_alignment_for_helper_role(tenant_app):
    owner_c = tenant_app.test_client()
    prod, cust = _register_and_seed(tenant_app, owner_c, "9444400004", "RBAC Shop", "Maggi", "Raju")

    with tenant_app.app_context():
        helper = User(store_id=1, role="helper", name="Helper Ram", phone="9555500005")
        helper.set_password("hpass")
        db.session.add(helper)
        db.session.commit()

    helper_c = tenant_app.test_client()
    assert helper_c.post("/api/v1/auth/login", json={"phone": "9555500005", "password": "hpass"}).status_code == 200

    # Helper blocked from customer khata & sales history & financial assistant queries
    assert helper_c.get(f"/api/v1/customers/{cust['customer_id']}/khata").status_code == 403
    assert helper_c.get("/api/v1/sales/history").status_code == 403
    assert helper_c.post("/api/v1/assistant/query", json={"question": "aaj ki total sale kitni hai?"}).status_code == 403
    assert helper_c.post("/api/v1/assistant/query", json={"question": "Raju ka udhaar kitna hai?"}).status_code == 403

    # Helper CAN check operational stock queries
    assert helper_c.post("/api/v1/assistant/query", json={"question": "low stock check"}).status_code == 200

    # Alerts redacts udhaar_alerts for helper while keeping low_stock_alerts
    helper_alerts = helper_c.get("/api/v1/alerts").get_json()
    assert helper_alerts["udhaar_alerts"] == []
    assert len(helper_alerts["low_stock_alerts"]) == 1

    owner_alerts = owner_c.get("/api/v1/alerts").get_json()
    assert len(owner_alerts["udhaar_alerts"]) == 1

    # Products list & search redact cost_price for helper
    h_prods = helper_c.get("/api/v1/products").get_json()
    assert h_prods[0]["cost_price"] is None
    h_search = helper_c.get("/api/v1/products/search?q=Maggi").get_json()
    assert h_search[0]["cost_price"] is None

    o_prods = owner_c.get("/api/v1/products").get_json()
    assert o_prods[0]["cost_price"] == 20.0
