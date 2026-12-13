from __future__ import annotations

import ast
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from werkzeug.security import generate_password_hash

from app import create_app
from app.extensions import db
from app.models import DailySKUState, Inventory, InventoryMovement, LostSale, Product, User
from app.services.state_engine import IST_TZ, compute_daily_state_for_store


@pytest.fixture
def app():
    app_obj = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    with app_obj.app_context():
        db.create_all()
        yield app_obj
        db.session.remove()
        db.drop_all()


def test_no_float_in_state_engine_or_intelligence_routes():
    for path_str in ("app/services/state_engine.py", "app/routes/intelligence.py"):
        tree = ast.parse(Path(path_str).read_text(encoding="utf-8"))
        float_calls = [
            node.lineno
            for node in ast.walk(tree)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "float"
        ]
        assert float_calls == [], f"Unexpected float() in {path_str}: {float_calls}"


def test_compute_daily_state_ist_aggregates_and_idempotent_refresh(app):
    client = app.test_client()
    client.post(
        "/api/v1/auth/register_owner",
        json={"store_name": "State Store", "name": "Owner", "phone": "9555000111", "password": "pass"},
    )

    p1 = Product(store_id=1, name="Atta 5kg", normalized_name="atta 5kg", unit="packet", price=Decimal("260.00"), cost_price=Decimal("220.00"))
    p2 = Product(store_id=1, name="Empty SKU", normalized_name="empty sku", unit="pc", price=Decimal("50.00"), cost_price=Decimal("40.00"))
    helper = User(store_id=1, name="Helper", phone="9555000222", password_hash=generate_password_hash("pass"), role="helper")
    db.session.add_all([p1, p2, helper])
    db.session.flush()

    # Final on_hand for p1 after Day D AND Day D+1 movements = 20 + 15 - 6.5 - 1 - 2 = 25.500
    db.session.add(Inventory(product_id=p1.product_id, quantity_on_hand=Decimal("25.500"), low_stock_threshold=Decimal("5.000")))
    db.session.add(Inventory(product_id=p2.product_id, quantity_on_hand=Decimal("0.000"), low_stock_threshold=Decimal("2.000")))

    day_d_ist = datetime(2026, 12, 10, 14, 0, tzinfo=IST_TZ)
    day_d_utc = day_d_ist.astimezone(timezone.utc)
    day_next_utc = (day_d_ist + timedelta(days=1)).astimezone(timezone.utc)

    db.session.add_all([
        InventoryMovement(store_id=1, product_id=p1.product_id, movement_type="STOCK_IN", quantity=Decimal("15.000"), previous_stock=Decimal("20.000"), new_stock=Decimal("35.000"), created_at=day_d_utc),
        InventoryMovement(store_id=1, product_id=p1.product_id, movement_type="SALE", quantity=Decimal("-6.500"), previous_stock=Decimal("35.000"), new_stock=Decimal("28.500"), created_at=day_d_utc),
        InventoryMovement(store_id=1, product_id=p1.product_id, movement_type="ADJUSTMENT", quantity=Decimal("-1.000"), previous_stock=Decimal("28.500"), new_stock=Decimal("27.500"), created_at=day_d_utc),
        # Next-day sale must NOT pollute Day D closing/sold
        InventoryMovement(store_id=1, product_id=p1.product_id, movement_type="SALE", quantity=Decimal("-2.000"), previous_stock=Decimal("27.500"), new_stock=Decimal("25.500"), created_at=day_next_utc),
        LostSale(store_id=1, product_id=p1.product_id, raw_spoken_name="atta", requested_qty=Decimal("3.000"), estimated_lost_revenue=Decimal("780.00"), reported_by_user_id=1, created_at=day_d_utc),
    ])
    db.session.commit()

    # Run snapshot refresh via API for 2026-12-10
    res1 = client.post(
        "/api/v1/intelligence/state/refresh",
        json={"snapshot_date": "2026-12-10"},
        headers={"X-Idempotency-Key": str(uuid.uuid4())},
    )
    assert res1.status_code == 200
    body = res1.get_json()
    assert body["success"] is True

    row_p1 = DailySKUState.query.filter_by(store_id=1, product_id=p1.product_id, snapshot_date=day_d_ist.date()).one()
    assert row_p1.opening_stock == Decimal("20.000")
    assert row_p1.units_received == Decimal("15.000")
    assert row_p1.units_sold == Decimal("6.500")
    assert row_p1.lost_sales_qty == Decimal("3.000")
    assert row_p1.closing_stock == Decimal("27.500")
    assert row_p1.was_out_of_stock is False
    assert row_p1.trapped_capital_amount == Decimal("6050.00")

    row_p2 = DailySKUState.query.filter_by(store_id=1, product_id=p2.product_id, snapshot_date=day_d_ist.date()).one()
    assert row_p2.opening_stock == Decimal("0.000")
    assert row_p2.closing_stock == Decimal("0.000")
    assert row_p2.was_out_of_stock is True

    # Re-run with new idempotency key -> idempotent upsert, zero duplicate rows
    res2 = client.post(
        "/api/v1/intelligence/state/refresh",
        json={"snapshot_date": "2026-12-10"},
        headers={"X-Idempotency-Key": str(uuid.uuid4())},
    )
    assert res2.status_code == 200
    assert DailySKUState.query.filter_by(store_id=1, snapshot_date=day_d_ist.date()).count() == 2

    # HELPER rejected with 403
    h_client = app.test_client()
    assert h_client.post("/api/v1/auth/login", json={"phone": "9555000222", "password": "pass"}).status_code == 200
    assert h_client.post(
        "/api/v1/intelligence/state/refresh",
        json={"snapshot_date": "2026-12-10"},
        headers={"X-Idempotency-Key": str(uuid.uuid4())},
    ).status_code == 403
