import typing
import uuid
from decimal import Decimal
from unittest.mock import patch

import pytest
from sqlalchemy.pool import StaticPool

from app import create_app
from app.extensions import db
from app.models import Customer, KhataEntry, Product, ProductSynonym, Store, User
from app.services.khata_engine import KhataEngine
from config import Config


@pytest.fixture
def app():
    app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "SQLALCHEMY_ENGINE_OPTIONS": {
                "poolclass": StaticPool,
                "connect_args": {"check_same_thread": False},
            },
            "SEED_DEMO": False,
        }
    )
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture
def two_stores(app):
    s_a = Store(name="Store Alpha", address="Pune")
    s_b = Store(name="Store Beta", address="Thane")
    db.session.add_all([s_a, s_b])
    db.session.flush()

    owner_a = User(store_id=s_a.store_id, phone="9000000101", name="Owner A", role="owner")
    owner_a.set_password("pass123")
    helper_a = User(store_id=s_a.store_id, phone="9000000102", name="Helper A", role="helper")
    helper_a.set_password("pass123")
    owner_b = User(store_id=s_b.store_id, phone="9000000201", name="Owner B", role="owner")
    owner_b.set_password("pass123")
    db.session.add_all([owner_a, helper_a, owner_b])
    db.session.flush()

    prod_a = Product(store_id=s_a.store_id, name="Sugar A 1kg", unit="kg", price=Decimal("45.00"), is_active=True)
    prod_b = Product(store_id=s_b.store_id, name="Oil B 1L", unit="litre", price=Decimal("150.00"), is_active=True)
    db.session.add_all([prod_a, prod_b])
    db.session.flush()

    from app.models import Inventory

    db.session.add_all(
        [
            Inventory(product_id=prod_a.product_id, quantity_on_hand=Decimal("20.000"), low_stock_threshold=Decimal("5.000")),
            Inventory(product_id=prod_b.product_id, quantity_on_hand=Decimal("10.000"), low_stock_threshold=Decimal("2.000")),
        ]
    )

    cust_a = Customer(store_id=s_a.store_id, name="Alpha Cust", phone="9111110001")
    cust_b = Customer(store_id=s_b.store_id, name="Beta Cust", phone="9222220002")
    db.session.add_all([cust_a, cust_b])
    db.session.commit()

    return {
        "store_a": s_a,
        "store_b": s_b,
        "owner_a_phone": "9000000101",
        "helper_a_phone": "9000000102",
        "owner_b_phone": "9000000201",
        "prod_a": prod_a,
        "prod_b": prod_b,
        "cust_a": cust_a,
        "cust_b": cust_b,
    }


def _login(client, phone: str):
    resp = client.post("/api/v1/auth/login", json={"phone": phone, "password": "pass123"})
    assert resp.status_code == 200


def test_cross_store_billing_create_and_confirm_rejects_foreign_customer(app, two_stores):
    client = app.test_client()
    _login(client, two_stores["owner_a_phone"])
    cust_b_id = two_stores["cust_b"].customer_id
    prod_a_id = two_stores["prod_a"].product_id

    # 1. Cross-store customer_id on /billing/create must return 404
    res_create = client.post(
        "/api/v1/billing/create",
        json={"customer_id": cust_b_id, "items": [{"product_id": prod_a_id, "quantity": 1}]},
    )
    assert res_create.status_code == 404

    # 2. Valid draft in Store A, then cross-store customer_id on /billing/confirm must return 404
    res_valid_draft = client.post(
        "/api/v1/billing/create",
        json={"items": [{"product_id": prod_a_id, "quantity": 2}]},
    )
    assert res_valid_draft.status_code == 201
    draft_id = res_valid_draft.get_json()["draft_bill_id"]

    res_confirm = client.post(
        "/api/v1/billing/confirm",
        json={
            "draft_bill_id": draft_id,
            "payment_status": "udhaar",
            "customer_id": cust_b_id,
            "idempotency_key": str(uuid.uuid4()),
        },
    )
    assert res_confirm.status_code == 404

    # Verify Store B customer Khata untouched and Store A inventory NOT deducted
    with app.app_context():
        assert KhataEngine.get_customer_balance(cust_b_id) == Decimal("0.00")
        assert KhataEntry.query.filter_by(customer_id=cust_b_id).count() == 0
        from app.models import Inventory

        inv_a = Inventory.query.filter_by(product_id=prod_a_id).first()
        assert Decimal(str(inv_a.quantity_on_hand)) == Decimal("20.000")


def test_cross_store_customer_read_and_payment_blocked(app, two_stores):
    client = app.test_client()
    _login(client, two_stores["owner_a_phone"])
    cust_b_id = two_stores["cust_b"].customer_id

    # Store A customer list never exposes Store B customer
    res_list = client.get("/api/v1/customers")
    assert res_list.status_code == 200
    returned_ids = {c["customer_id"] for c in res_list.get_json()}
    assert cust_b_id not in returned_ids

    # Store A cannot read Store B customer Khata
    res_khata = client.get(f"/api/v1/customers/{cust_b_id}/khata")
    assert res_khata.status_code == 404

    # Store A cannot post payment to Store B customer
    res_pay = client.post(
        "/api/v1/payments",
        json={"customer_id": cust_b_id, "amount": 50.0, "idempotency_key": str(uuid.uuid4())},
    )
    assert res_pay.status_code == 404


def test_cross_store_voice_feedback_rejects_foreign_product(app, two_stores):
    client = app.test_client()
    _login(client, two_stores["owner_a_phone"])
    prod_b_id = two_stores["prod_b"].product_id

    res = client.post(
        "/api/v1/voice/feedback",
        json={"spoken_text": "tel", "chosen_product_id": prod_b_id},
    )
    assert res.status_code == 404

    with app.app_context():
        assert ProductSynonym.query.filter_by(store_id=two_stores["store_a"].store_id, maps_to_product_id=prod_b_id).count() == 0


def test_sales_history_requires_login_and_owner_role(app, two_stores):
    client = app.test_client()

    # Unauthenticated -> 401
    res_unauth = client.get("/api/v1/sales/history")
    assert res_unauth.status_code == 401

    # Helper -> 403
    _login(client, two_stores["helper_a_phone"])
    res_helper = client.get("/api/v1/sales/history")
    assert res_helper.status_code == 403

    # Owner -> 200
    client.post("/api/v1/auth/logout")
    _login(client, two_stores["owner_a_phone"])
    res_owner = client.get("/api/v1/sales/history")
    assert res_owner.status_code == 200


def test_config_twilio_attributes_present_and_receipts_safe(app, two_stores):
    for attr in ("TWILIO_AUTH_TOKEN", "TWILIO_WHATSAPP_NUMBER", "TWILIO_PHONE_NUMBER"):
        assert hasattr(Config, attr), f"Missing Config.{attr}"

    client = app.test_client()
    _login(client, two_stores["owner_a_phone"])
    prod_a_id = two_stores["prod_a"].product_id
    cust_a_id = two_stores["cust_a"].customer_id

    res_d = client.post(
        "/api/v1/billing/create",
        json={"customer_id": cust_a_id, "items": [{"product_id": prod_a_id, "quantity": 1}]},
    )
    did = res_d.get_json()["draft_bill_id"]
    res_c = client.post(
        "/api/v1/billing/confirm",
        json={"draft_bill_id": did, "payment_status": "paid", "idempotency_key": str(uuid.uuid4())},
    )
    txn_id = res_c.get_json()["txn_id"]

    with patch.object(Config, "TWILIO_ACCOUNT_SID", "AC_test_sid"), \
         patch.object(Config, "TWILIO_AUTH_TOKEN", None):
        res_r = client.post("/api/v1/receipts/generate", json={"txn_id": txn_id, "send_via": "whatsapp"})
        assert res_r.status_code == 200


def test_brain_routes_tuple_type_hint_evaluates_cleanly():
    from app.brain.routes import UserBrainRateLimiter

    hints = typing.get_type_hints(UserBrainRateLimiter.is_allowed)
    assert "return" in hints

