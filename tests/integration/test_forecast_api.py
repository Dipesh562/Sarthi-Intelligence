from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from werkzeug.security import generate_password_hash

from app import create_app
from app.extensions import db
from app.models import (
    DailySKUState,
    DemandForecastLog,
    Inventory,
    InventoryMovement,
    Product,
    Store,
    Transaction,
    User,
)
from app.services.state_engine import IST_TZ, compute_daily_state_for_store


@pytest.fixture
def app():
    app_obj = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    with app_obj.app_context():
        db.create_all()
        yield app_obj
        db.session.remove()
        db.drop_all()


def _create_products_and_seed(store_id: int, user_id: int, days_range):
    p_fast = Product.query.filter_by(store_id=store_id, normalized_name="amul milk 1l").first()
    p_safe = Product.query.filter_by(store_id=store_id, normalized_name="atta 10kg").first()
    if p_fast is None:
        p_fast = Product(
            store_id=store_id,
            name="Amul Milk 1L",
            normalized_name="amul milk 1l",
            unit="packet",
            price=Decimal("64.00"),
            cost_price=Decimal("58.00"),
        )
        p_safe = Product(
            store_id=store_id,
            name="Atta 10kg",
            normalized_name="atta 10kg",
            unit="bag",
            price=Decimal("420.00"),
            cost_price=Decimal("370.00"),
        )
        db.session.add_all([p_fast, p_safe])
        db.session.flush()
        db.session.add(Inventory(product_id=p_fast.product_id, quantity_on_hand=Decimal("5.000"), low_stock_threshold=Decimal("5.000")))
        db.session.add(Inventory(product_id=p_safe.product_id, quantity_on_hand=Decimal("100.000"), low_stock_threshold=Decimal("5.000")))

    today_ist = datetime.now(IST_TZ).date()
    for d_off in days_range:
        d_ist = today_ist - timedelta(days=d_off)
        ts = datetime(d_ist.year, d_ist.month, d_ist.day, 11, 0, tzinfo=IST_TZ).astimezone(timezone.utc)
        db.session.add(
            Transaction(
                store_id=store_id,
                invoice_number=f"INV-FC-{store_id}-{d_off}",
                total=Decimal("1160.00"),
                payment_status="paid",
                created_by_user_id=user_id,
                created_at=ts,
            )
        )
        db.session.add(
            InventoryMovement(
                store_id=store_id,
                product_id=p_fast.product_id,
                movement_type="SALE",
                quantity=Decimal("-5.000"),
                previous_stock=Decimal("20.000"),
                new_stock=Decimal("15.000"),
                created_at=ts,
            )
        )
        db.session.add(
            InventoryMovement(
                store_id=store_id,
                product_id=p_safe.product_id,
                movement_type="SALE",
                quantity=Decimal("-2.000"),
                previous_stock=Decimal("110.000"),
                new_stock=Decimal("108.000"),
                created_at=ts,
            )
        )
    db.session.commit()
    for d_off in days_range:
        compute_daily_state_for_store(store_id, target_date=today_ist - timedelta(days=d_off))
    return p_fast, p_safe


def test_forecasts_endpoint_rbac_urgency_sorting_cold_start_and_cli_job(app):
    client = app.test_client()
    reg = client.post(
        "/api/v1/auth/register_owner",
        json={"store_name": "Forecast Kirana", "name": "Owner", "phone": "9666000111", "password": "pass"},
    )
    assert reg.status_code in (200, 201)
    owner_id = User.query.filter_by(phone="9666000111").one().user_id
    helper = User(store_id=1, name="Helper", phone="9666000222", password_hash=generate_password_hash("pass"), role="helper")
    store2 = Store(name="Other Kirana", address="Pune, MH")
    db.session.add_all([helper, store2])
    db.session.flush()
    p_other = Product(
        store_id=store2.store_id,
        name="Secret Store2 Saffron",
        normalized_name="secret store2 saffron",
        unit="gm",
        price=Decimal("500.00"),
        cost_price=Decimal("400.00"),
    )
    db.session.add(p_other)
    db.session.flush()
    db.session.add(Inventory(product_id=p_other.product_id, quantity_on_hand=Decimal("1.000"), low_stock_threshold=Decimal("5.000")))
    db.session.commit()

    # Cold start store (3 billing days) -> TIER_0_COLD, velocity/days_until_stockout suppressed (None)
    p_fast, p_safe = _create_products_and_seed(store_id=1, user_id=owner_id, days_range=[3, 2, 1])
    res_cold = client.get("/api/v1/intelligence/forecasts")
    assert res_cold.status_code == 200
    body_cold = res_cold.get_json()
    assert body_cold["success"] is True
    assert body_cold["data"]["data_maturity"]["tier"] == "TIER_0_COLD"
    assert all(it["censored_velocity"] is None for it in body_cold["data"]["items"])

    # Extend to 8 active billing days (days 8..4 + 3..1) -> TIER_1_VELOCITY
    _create_products_and_seed(store_id=1, user_id=owner_id, days_range=[8, 7, 6, 5, 4])

    # Refresh state via CLI job and verify DemandForecastLog creation + DailySKUState updates
    from app.cli import run_daily_state_all_stores

    yesterday_ist = datetime.now(IST_TZ).date() - timedelta(days=1)
    cli_summary = run_daily_state_all_stores(target_date=yesterday_ist)
    assert cli_summary["forecasts_computed"] >= 2

    st_fast = DailySKUState.query.filter_by(store_id=1, product_id=p_fast.product_id, snapshot_date=yesterday_ist).one()
    assert st_fast.censored_daily_velocity is not None
    assert st_fast.days_until_stockout is not None
    assert DemandForecastLog.query.filter_by(store_id=1, product_id=p_fast.product_id).count() >= 1

    # Query API as owner -> sorted by urgency (p_fast stock 5 / ~10/day <= 1 day cover FIRST)
    res_all = client.get("/api/v1/intelligence/forecasts")
    assert res_all.status_code == 200
    items = res_all.get_json()["data"]["items"]
    assert items[0]["name"] == "Amul Milk 1L"
    assert items[0]["stockout_risk"] == "CRITICAL_STOCKOUT_RISK"
    assert all(it["name"] != "Secret Store2 Saffron" for it in items)

    # ?filter=critical excludes well-stocked Atta 10kg
    res_crit = client.get("/api/v1/intelligence/forecasts?filter=critical")
    crit_names = [it["name"] for it in res_crit.get_json()["data"]["items"]]
    assert "Amul Milk 1L" in crit_names
    assert "Atta 10kg" not in crit_names

    # Helper gets 403
    client.post("/api/v1/auth/logout")
    client.post("/api/v1/auth/login", json={"phone": "9666000222", "password": "pass"})
    res_helper = client.get("/api/v1/intelligence/forecasts")
    assert res_helper.status_code == 403
