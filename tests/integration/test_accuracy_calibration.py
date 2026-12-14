from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from werkzeug.security import generate_password_hash

from app import create_app
from app.extensions import db
from app.models import CopilotRecommendation, DailySKUState, DemandForecastLog, Inventory, Product, User
from app.services.state_engine import IST_TZ


@pytest.fixture
def app():
    app_obj = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    with app_obj.app_context():
        db.create_all()
        yield app_obj
        db.session.remove()
        db.drop_all()


def test_accuracy_calibration_endpoint_and_rbac(app):
    client = app.test_client()
    client.post(
        "/api/v1/auth/register_owner",
        json={"store_name": "Accuracy Store", "name": "Owner", "phone": "9955000111", "password": "pass"},
    )
    helper = User(store_id=1, name="Helper", phone="9955000222", password_hash=generate_password_hash("pass"), role="helper")
    p = Product(store_id=1, name="Sugar 1kg", normalized_name="sugar 1kg", unit="kg", price=Decimal("45.00"), cost_price=Decimal("40.00"))
    db.session.add_all([helper, p])
    db.session.flush()
    db.session.add(Inventory(product_id=p.product_id, quantity_on_hand=Decimal("20.000"), low_stock_threshold=Decimal("5.000")))

    today = datetime.now(IST_TZ).date()
    fc_date = today - timedelta(days=10)
    db.session.add(DemandForecastLog(store_id=1, product_id=p.product_id, forecast_date=fc_date, horizon_days=7, model_used="CENSORED_MA", predicted_demand_qty=Decimal("21.000")))
    for d in range(-6, 8):
        db.session.add(
            DailySKUState(
                store_id=1,
                product_id=p.product_id,
                snapshot_date=fc_date + timedelta(days=d),
                opening_stock=Decimal("20.000"),
                units_sold=Decimal("2.000"),
                units_received=Decimal("0.000"),
                closing_stock=Decimal("18.000"),
                lost_sales_qty=Decimal("0.000"),
                was_out_of_stock=False,
            )
        )
    db.session.add(CopilotRecommendation(store_id=1, product_id=p.product_id, briefing_date=today, action_type="REORDER_URGENT", priority_rank=1, recommended_qty=Decimal("10.000"), rupee_impact=Decimal("400.00"), explanation_context={}, explanation_text="Test", merchant_action="ACCEPTED"))
    db.session.commit()

    res = client.get("/api/v1/intelligence/accuracy?window_days=30")
    assert res.status_code == 200
    data = res.get_json()["data"]
    assert data["evaluated_count"] == 1
    assert Decimal(data["mae"]) == Decimal("7.000")
    assert Decimal(data["wape"]) == Decimal("50.00")
    assert data["top_over_forecasted"][0]["name"] == "Sugar 1kg"
    assert data["recommendation_acceptance"]["accepted"] == 1
    assert Decimal(data["recommendation_acceptance"]["acceptance_rate_pct"]) == Decimal("100.00")

    client.post("/api/v1/auth/logout")
    client.post("/api/v1/auth/login", json={"phone": "9955000222", "password": "pass"})
    assert client.get("/api/v1/intelligence/accuracy").status_code == 403
