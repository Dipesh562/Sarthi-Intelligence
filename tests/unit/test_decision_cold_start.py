from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app import create_app
from app.extensions import db
from app.models import Customer, Inventory, InventoryMovement, KhataEntry, MarginAlert, Product, Transaction, User
from app.services.decision_engine import generate_morning_briefing
from app.services.state_engine import IST_TZ, compute_daily_state_for_store


@pytest.fixture
def app():
    app_obj = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    with app_obj.app_context():
        db.create_all()
        yield app_obj
        db.session.remove()
        db.drop_all()


def test_cold_start_store_suppresses_velocity_reorders(app):
    client = app.test_client()
    client.post(
        "/api/v1/auth/register_owner",
        json={"store_name": "Cold Kirana", "name": "Owner", "phone": "9833000111", "password": "pass"},
    )
    owner = User.query.filter_by(phone="9833000111").one()

    p = Product(store_id=1, name="Cold Rice 5kg", normalized_name="cold rice 5kg", unit="bag", price=Decimal("320.00"), cost_price=Decimal("280.00"))
    c = Customer(store_id=1, name="Mahesh", phone="9833000222")
    db.session.add_all([p, c])
    db.session.flush()
    db.session.add(Inventory(product_id=p.product_id, quantity_on_hand=Decimal("2.000"), low_stock_threshold=Decimal("5.000")))

    # Only 2 active billing days -> TIER_0_COLD
    today_ist = datetime.now(IST_TZ).date()
    for d_off in (2, 1):
        d_ist = today_ist - timedelta(days=d_off)
        ts = datetime(d_ist.year, d_ist.month, d_ist.day, 12, 0, tzinfo=IST_TZ).astimezone(timezone.utc)
        db.session.add(Transaction(store_id=1, invoice_number=f"INV-C-{d_off}", total=Decimal("640.00"), payment_status="paid", created_by_user_id=owner.user_id, created_at=ts))
        db.session.add(InventoryMovement(store_id=1, product_id=p.product_id, movement_type="SALE", quantity=Decimal("-2.000"), previous_stock=Decimal("6.000"), new_stock=Decimal("4.000"), created_at=ts))

    db.session.add(KhataEntry(store_id=1, customer_id=c.customer_id, amount=Decimal("600.00"), type="credit", recorded_by_user_id=owner.user_id, created_at=datetime.now(timezone.utc) - timedelta(days=18)))
    db.session.add(MarginAlert(store_id=1, product_id=p.product_id, old_cost_price=Decimal("250.00"), new_cost_price=Decimal("280.00"), selling_price=Decimal("320.00"), old_margin_pct=Decimal("21.88"), new_margin_pct=Decimal("12.50"), suggested_selling_price=Decimal("359.00"), status="OPEN"))
    db.session.commit()

    for d_off in (2, 1):
        compute_daily_state_for_store(1, target_date=today_ist - timedelta(days=d_off))

    briefing = generate_morning_briefing(1, lang="en", as_of_date=today_ist - timedelta(days=1), persist=True, synthesize_audio=False)
    assert briefing["data_maturity"]["tier"] == "TIER_0_COLD"
    assert briefing["data_confidence"] == "LOW_DATA_CONFIDENCE"

    action_types = [a["action_type"] for a in briefing["actions"]]
    # Zero velocity-driven reorders or dead-stock avoid recommendations on TIER_0_COLD
    assert "REORDER_URGENT" not in action_types
    assert "AVOID_DEAD_STOCK" not in action_types
    # Factual low-stock + Khata + Margin still surfaced safely
    assert set(action_types) == {"LOW_STOCK_FACTUAL", "KHATA_OVERDUE", "MARGIN_ALERT"}
