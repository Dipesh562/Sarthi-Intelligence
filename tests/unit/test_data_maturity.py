from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app import create_app
from app.extensions import db
from app.models import Store, Transaction, User
from app.services.state_engine import (
    IST_TZ,
    TIER_0_COLD,
    TIER_1_VELOCITY,
    TIER_2_PATTERN,
    get_store_data_maturity,
)


@pytest.fixture
def app():
    app_obj = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    with app_obj.app_context():
        db.create_all()
        yield app_obj
        db.session.remove()
        db.drop_all()


def _seed_billing_days(store_id: int, user_id: int, days_ago_list: list[int], ref_date: date):
    for idx, d_ago in enumerate(days_ago_list):
        dt_ist = datetime.combine(ref_date - timedelta(days=d_ago), datetime.min.time(), tzinfo=IST_TZ) + timedelta(hours=12)
        db.session.add(
            Transaction(
                store_id=store_id,
                invoice_number=f"INV-MAT-{store_id}-{d_ago}-{idx}",
                total=Decimal("100.00"),
                payment_status="paid",
                created_by_user_id=user_id,
                created_at=dt_ist.astimezone(timezone.utc),
            )
        )
    db.session.commit()


def test_canonical_data_maturity_c6_tiers_and_dcs(app):
    ref_date = date(2026, 12, 13)
    store = Store(name="Maturity Store")
    db.session.add(store)
    db.session.flush()
    owner = User(store_id=store.store_id, name="Owner", phone="9666000111", password_hash="h", role="owner")
    db.session.add(owner)
    db.session.commit()

    # Case 1: 5 total billing days (< 7) -> TIER_0_COLD even if 5/7 recent
    _seed_billing_days(store.store_id, owner.user_id, [0, 1, 2, 3, 4], ref_date)
    m0 = get_store_data_maturity(store.store_id, as_of_date=ref_date)
    assert m0["tier"] == TIER_0_COLD
    assert m0["active_billing_days_total"] == 5
    assert m0["dcs_score"] == Decimal("1.00")
    assert m0["allow_velocity_forecasts"] is False

    # Case 2: 10 total days, but only 2 active days in last 7 -> DCS 0.40 < 0.60 -> TIER_0_COLD
    Transaction.query.delete()
    db.session.commit()
    _seed_billing_days(store.store_id, owner.user_id, [0, 2, 10, 11, 12, 13, 14, 15, 16, 17], ref_date)
    m_low_dcs = get_store_data_maturity(store.store_id, as_of_date=ref_date)
    assert m_low_dcs["tier"] == TIER_0_COLD
    assert m_low_dcs["active_billing_days_total"] == 10
    assert m_low_dcs["dcs_score"] == Decimal("0.40")
    assert m_low_dcs["allow_velocity_forecasts"] is False

    # Case 3: Add 1 more day in last 7 -> 3/5 DCS = 0.60 -> TIER_1_VELOCITY
    _seed_billing_days(store.store_id, owner.user_id, [4], ref_date)
    m1 = get_store_data_maturity(store.store_id, as_of_date=ref_date)
    assert m1["tier"] == TIER_1_VELOCITY
    assert m1["dcs_score"] == Decimal("0.60")
    assert m1["allow_velocity_forecasts"] is True
    assert m1["allow_pattern_forecasts"] is False

    # Case 4: >= 60 billing days & DCS >= 0.70 requires pattern_backtest_passed=True for TIER_2_PATTERN
    Transaction.query.delete()
    db.session.commit()
    _seed_billing_days(store.store_id, owner.user_id, list(range(60)), ref_date)
    m2_no_bt = get_store_data_maturity(store.store_id, as_of_date=ref_date, pattern_backtest_passed=False)
    assert m2_no_bt["tier"] == TIER_1_VELOCITY
    m2_ok = get_store_data_maturity(store.store_id, as_of_date=ref_date, pattern_backtest_passed=True)
    assert m2_ok["tier"] == TIER_2_PATTERN
    assert m2_ok["allow_pattern_forecasts"] is True


def test_data_maturity_endpoint_contract(app):
    client = app.test_client()
    client.post(
        "/api/v1/auth/register_owner",
        json={"store_name": "Mat API Store", "name": "Owner", "phone": "9666000222", "password": "pass"},
    )
    res = client.get("/api/v1/intelligence/data-maturity")
    assert res.status_code == 200
    body = res.get_json()
    assert body["success"] is True
    assert body["meta"]["request_id"]
    assert body["data"]["tier"] == TIER_0_COLD
