from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app import create_app
from app.extensions import db
from app.models import DailySKUState, DemandForecastLog, Inventory, Product
from app.services.forecast_engine import compute_store_forecasts, evaluate_past_forecasts
from app.services.state_engine import IST_TZ


@pytest.fixture
def app():
    app_obj = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    with app_obj.app_context():
        db.create_all()
        yield app_obj
        db.session.remove()
        db.drop_all()


def test_forecast_evaluation_c9_metrics_and_null_ape_on_zero_actual(app):
    client = app.test_client()
    client.post(
        "/api/v1/auth/register_owner",
        json={"store_name": "Telemetry Kirana", "name": "Owner", "phone": "9777000111", "password": "pass"},
    )
    p = Product(
        store_id=1,
        name="Zero Test Sugar 1kg",
        normalized_name="zero test sugar 1kg",
        unit="kg",
        price=Decimal("45.00"),
        cost_price=Decimal("40.00"),
    )
    db.session.add(p)
    db.session.flush()
    db.session.add(Inventory(product_id=p.product_id, quantity_on_hand=Decimal("20.000"), low_stock_threshold=Decimal("5.000")))

    # Create a past forecast log issued 10 days ago with horizon 7 days (predicted 14 units)
    today = date(2026, 12, 20)
    fc_date = today - timedelta(days=10)
    log_zero = DemandForecastLog(
        store_id=1,
        product_id=p.product_id,
        forecast_date=fc_date,
        horizon_days=7,
        model_used="CENSORED_MA",
        predicted_demand_qty=Decimal("14.000"),
    )
    db.session.add(log_zero)

    # Seed actual DailySKUState rows for evaluation window with 0 actual sales (C9 test!)
    for d in range(1, 8):
        db.session.add(
            DailySKUState(
                store_id=1,
                product_id=p.product_id,
                snapshot_date=fc_date + timedelta(days=d),
                opening_stock=Decimal("20.000"),
                units_sold=Decimal("0.000"),
                units_received=Decimal("0.000"),
                closing_stock=Decimal("20.000"),
                lost_sales_qty=Decimal("0.000"),
                was_out_of_stock=False,
            )
        )
    db.session.commit()

    eval_out = evaluate_past_forecasts(store_id=1, as_of_date=today)
    assert eval_out["evaluated_count"] == 1
    db.session.refresh(log_zero)
    assert log_zero.actual_demand_qty == Decimal("0.000")
    assert log_zero.absolute_error == Decimal("14.000")
    # C9: ape_percent MUST be NULL when actual == 0 (never raise ZeroDivisionError)
    assert log_zero.ape_percent is None

    summary = eval_out["summary"]
    assert summary["evaluated_count"] == 1
    assert summary["mae"] == Decimal("14.000")
    assert summary["wape"] is None  # sum(actual) == 0 -> WAPE undefined
    # Excess = (14 - 0) * cost 40.00 = 560.00 INR
    assert summary["simulated_excess_stock_inr"] == Decimal("560.00")

    # Add second log with positive actual sales and evaluate C9 WAPE & MASE
    fc_date_2 = today - timedelta(days=8)
    p2 = Product(
        store_id=1,
        name="Active Dal 1kg",
        normalized_name="active dal 1kg",
        unit="kg",
        price=Decimal("120.00"),
        cost_price=Decimal("100.00"),
    )
    db.session.add(p2)
    db.session.flush()
    db.session.add(Inventory(product_id=p2.product_id, quantity_on_hand=Decimal("30.000"), low_stock_threshold=Decimal("5.000")))

    for d in range(-6, 8):
        db.session.add(
            DailySKUState(
                store_id=1,
                product_id=p2.product_id,
                snapshot_date=fc_date_2 + timedelta(days=d),
                opening_stock=Decimal("30.000"),
                units_sold=Decimal("2.000") if d <= 0 else Decimal("3.000"),
                units_received=Decimal("0.000"),
                closing_stock=Decimal("28.000"),
                lost_sales_qty=Decimal("0.000"),
                was_out_of_stock=False,
            )
        )
    log_pos = DemandForecastLog(
        store_id=1,
        product_id=p2.product_id,
        forecast_date=fc_date_2,
        horizon_days=7,
        model_used="CENSORED_MA",
        predicted_demand_qty=Decimal("14.000"),
    )
    db.session.add(log_pos)
    db.session.commit()

    eval_out_2 = evaluate_past_forecasts(store_id=1, as_of_date=today)
    assert eval_out_2["evaluated_count"] == 1
    db.session.refresh(log_pos)
    assert log_pos.actual_demand_qty == Decimal("21.000")
    assert log_pos.absolute_error == Decimal("7.000")
    assert log_pos.ape_percent == Decimal("33.33")

    summary_2 = eval_out_2["summary"]
    assert summary_2["evaluated_count"] == 2
    assert summary_2["mae"] == Decimal("10.500")
    assert summary_2["wape"] == Decimal("100.00")  # (14+7)/(0+21)*100 = 100.00
    assert summary_2["simulated_stockout_days"] == 1
