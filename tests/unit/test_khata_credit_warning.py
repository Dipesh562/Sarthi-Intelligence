from __future__ import annotations

import ast
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import pytest

from app import create_app
from app.extensions import db
from app.models import Customer, Inventory, KhataEntry, Product, Store, User
from app.services.billing_engine import BillingEngine
from app.services.khata_engine import KhataEngine
from config import Config


@pytest.fixture
def app():
    app_obj = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    with app_obj.app_context():
        db.create_all()
        yield app_obj
        db.session.remove()
        db.drop_all()


def test_no_float_in_khata_engine_or_alerts():
    for path_str in ("app/services/khata_engine.py", "app/routes/alerts.py"):
        tree = ast.parse(Path(path_str).read_text(encoding="utf-8"))
        float_calls = [
            node.lineno
            for node in ast.walk(tree)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "float"
        ]
        assert float_calls == [], f"Unexpected float() in {path_str}: {float_calls}"


def test_fifo_unpaid_aging_and_credit_warning_thresholds(app):
    now = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
    store_a = Store(name="Khata Store A")
    store_b = Store(name="Khata Store B")
    db.session.add_all([store_a, store_b])
    db.session.flush()

    owner = User(store_id=store_a.store_id, name="Owner A", phone="9777777777", password_hash="h", role="owner")
    cust = Customer(store_id=store_a.store_id, name="Ramesh", phone="9777777778")
    db.session.add_all([owner, cust])
    db.session.flush()

    # Day -25: Rs 400 credit; Day -15: Rs 300 payment (leaves Rs 100 from Day -25 unpaid); Day -10: Rs 500 credit
    e1 = KhataEntry(store_id=store_a.store_id, customer_id=cust.customer_id, amount=Decimal("400.00"), type="credit", recorded_by_user_id=owner.user_id, created_at=now - timedelta(days=25))
    e2 = KhataEntry(store_id=store_a.store_id, customer_id=cust.customer_id, amount=Decimal("300.00"), type="payment", recorded_by_user_id=owner.user_id, created_at=now - timedelta(days=15))
    e3 = KhataEntry(store_id=store_a.store_id, customer_id=cust.customer_id, amount=Decimal("500.00"), type="credit", recorded_by_user_id=owner.user_id, created_at=now - timedelta(days=10))
    db.session.add_all([e1, e2, e3])
    db.session.commit()

    # Total balance = 900 - 300 = 600 (> 500), oldest unpaid FIFO = Day -25 (25 > 14)
    warn = KhataEngine.get_customer_credit_warning(store_a.store_id, cust.customer_id, as_of=now)
    assert warn is not None
    assert warn["balance"] == Decimal("600.00")
    assert warn["oldest_unpaid_days"] == 25
    assert warn["risk_level"] == "MEDIUM"
    assert "600.00" in warn["message"]

    # Tenant isolation check: wrong store returns None
    assert KhataEngine.get_customer_credit_warning(store_b.store_id, cust.customer_id, as_of=now) is None

    # Paying Rs 100 clears Day -25 credit completely -> balance 500 (not > 500) & oldest becomes 10d -> warning clears
    e4 = KhataEntry(store_id=store_a.store_id, customer_id=cust.customer_id, amount=Decimal("100.00"), type="payment", recorded_by_user_id=owner.user_id, created_at=now - timedelta(days=1))
    db.session.add(e4)
    db.session.commit()
    assert KhataEngine.get_customer_credit_warning(store_a.store_id, cust.customer_id, as_of=now) is None


def test_draft_bill_voice_and_alerts_surface_real_credit_aging(app):
    client = app.test_client()
    client.post(
        "/api/v1/auth/register_owner",
        json={"store_name": "Alerts Store", "name": "Owner", "phone": "9888888881", "password": "pass"},
    )
    prod = Product(store_id=1, name="Sugar 1kg", normalized_name="sugar 1kg", unit="kg", price=Decimal("45.00"), is_active=True)
    cust = Customer(store_id=1, name="Suresh", phone="9888888882")
    db.session.add_all([prod, cust])
    db.session.flush()
    db.session.add(Inventory(product_id=prod.product_id, quantity_on_hand=Decimal("20"), low_stock_threshold=Decimal("5")))
    db.session.add(
        KhataEntry(
            store_id=1,
            customer_id=cust.customer_id,
            amount=Decimal("2500.00"),
            type="credit",
            recorded_by_user_id=1,
            created_at=datetime.now(timezone.utc) - timedelta(days=35),
        )
    )
    db.session.commit()

    # Draft bill includes credit_warning
    draft = BillingEngine.create_draft_bill(1, [{"product_id": prod.product_id, "quantity": Decimal("1")}], customer_id=cust.customer_id)
    assert draft["credit_warning"] is not None
    assert draft["credit_warning"]["risk_level"] == "HIGH"
    assert draft["credit_warning"]["oldest_unpaid_days"] >= 35

    # Feature flag toggle hides warning cleanly
    with patch.object(Config, "ENABLE_CREDIT_WARNING", False):
        draft_off = BillingEngine.create_draft_bill(1, [{"product_id": prod.product_id, "quantity": Decimal("1")}], customer_id=cust.customer_id)
        assert draft_off["credit_warning"] is None

    # /voice/process_bill returns top-level credit_warning
    voice_res = client.post("/api/v1/voice/process_bill", json={"transcript": "Suresh ke khate me 1 kilo sugar"})
    assert voice_res.status_code == 201
    v_data = voice_res.get_json()
    assert v_data["credit_warning"] is not None
    assert v_data["credit_warning"]["risk_level"] == "HIGH"

    # /alerts returns real oldest_unpaid_days and risk_level for owner
    alerts_res = client.get("/api/v1/alerts")
    assert alerts_res.status_code == 200
    u_alerts = alerts_res.get_json()["udhaar_alerts"]
    assert len(u_alerts) == 1
    assert u_alerts[0]["oldest_unpaid_days"] >= 35
    assert u_alerts[0]["risk_level"] == "HIGH"
