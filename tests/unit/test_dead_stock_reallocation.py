from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app import create_app
from app.extensions import db
from app.models import DailySKUState, Inventory, InventoryMovement, Product, Transaction, User
from app.services.decision_engine import evaluate_store_sku_decisions
from app.services.state_engine import IST_TZ, compute_daily_state_for_store


@pytest.fixture
def app():
    app_obj = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    with app_obj.app_context():
        db.create_all()
        yield app_obj
        db.session.remove()
        db.drop_all()


def test_dead_stock_cash_reallocation_pairs_with_urgent_sku(app):
    client = app.test_client()
    client.post(
        "/api/v1/auth/register_owner",
        json={"store_name": "Realloc Kirana", "name": "Owner", "phone": "9811000111", "password": "pass"},
    )
    owner_id = User.query.filter_by(phone="9811000111").one().user_id

    # 1. Urgent fast-mover (stock 5, sells 5/day -> 1 day cover -> CRITICAL)
    p_urgent = Product(store_id=1, name="Amul Milk 1L", normalized_name="amul milk 1l", unit="packet", price=Decimal("64.00"), cost_price=Decimal("55.00"))
    # 2. Dead-stock biscuit (stock 60 @ cost 30 = 1800 INR >= 500, sells 1/day -> 60d cover -> DEAD_STOCK_AVOID)
    p_dead = Product(store_id=1, name="Slow Luxury Biscuit", normalized_name="slow luxury biscuit", unit="pack", price=Decimal("35.00"), cost_price=Decimal("30.00"))
    # 3. Low-value slow SKU (>30d cover, trapped capital 200 INR < 500 -> POSTPONED, not DEAD_STOCK_AVOID)
    p_cheap = Product(store_id=1, name="Cheap Candle", normalized_name="cheap candle", unit="pc", price=Decimal("10.00"), cost_price=Decimal("5.00"))
    # 4. 14-30d healthy buffer SKU (stock 40, sells 2/day -> 20d cover -> POSTPONED)
    p_postponed = Product(store_id=1, name="Tata Tea 250g", normalized_name="tata tea 250g", unit="pack", price=Decimal("140.00"), cost_price=Decimal("120.00"))

    db.session.add_all([p_urgent, p_dead, p_cheap, p_postponed])
    db.session.flush()
    db.session.add_all([
        Inventory(product_id=p_urgent.product_id, quantity_on_hand=Decimal("5.000"), low_stock_threshold=Decimal("5.000")),
        Inventory(product_id=p_dead.product_id, quantity_on_hand=Decimal("60.000"), low_stock_threshold=Decimal("5.000")),
        Inventory(product_id=p_cheap.product_id, quantity_on_hand=Decimal("40.000"), low_stock_threshold=Decimal("2.000")),
        Inventory(product_id=p_postponed.product_id, quantity_on_hand=Decimal("40.000"), low_stock_threshold=Decimal("5.000")),
    ])

    today_ist = datetime.now(IST_TZ).date()
    for d_off in range(8, 0, -1):
        d_ist = today_ist - timedelta(days=d_off)
        ts = datetime(d_ist.year, d_ist.month, d_ist.day, 12, 0, tzinfo=IST_TZ).astimezone(timezone.utc)
        db.session.add(Transaction(store_id=1, invoice_number=f"INV-R-{d_off}", total=Decimal("500.00"), payment_status="paid", created_by_user_id=owner_id, created_at=ts))
        db.session.add(InventoryMovement(store_id=1, product_id=p_urgent.product_id, movement_type="SALE", quantity=Decimal("-5.000"), previous_stock=Decimal("20.000"), new_stock=Decimal("15.000"), created_at=ts))
        db.session.add(InventoryMovement(store_id=1, product_id=p_dead.product_id, movement_type="SALE", quantity=Decimal("-1.000"), previous_stock=Decimal("68.000"), new_stock=Decimal("67.000"), created_at=ts))
        db.session.add(InventoryMovement(store_id=1, product_id=p_cheap.product_id, movement_type="SALE", quantity=Decimal("-1.000"), previous_stock=Decimal("48.000"), new_stock=Decimal("47.000"), created_at=ts))
        db.session.add(InventoryMovement(store_id=1, product_id=p_postponed.product_id, movement_type="SALE", quantity=Decimal("-2.000"), previous_stock=Decimal("56.000"), new_stock=Decimal("54.000"), created_at=ts))
    db.session.commit()
    for d_off in range(8, 0, -1):
        compute_daily_state_for_store(1, target_date=today_ist - timedelta(days=d_off))

    res = evaluate_store_sku_decisions(store_id=1, as_of_date=today_ist - timedelta(days=1))
    assert any(r["product_name"] == "Amul Milk 1L" for r in res["reorder_actions"])
    assert len(res["dead_stock_actions"]) == 1
    ds = res["dead_stock_actions"][0]
    assert ds["product_name"] == "Slow Luxury Biscuit"
    assert ds["recommended_qty"] == Decimal("0.000")
    assert ds["avoided_spend_inr"] == Decimal("1800.00")
    assert ds["paired_product_name"] == "Amul Milk 1L"

    postponed_names = {x["product_name"]: x["band"] for x in res["postponed_items"]}
    assert postponed_names["Tata Tea 250g"] == "POSTPONED"
    assert postponed_names["Cheap Candle"] == "POSTPONED"
