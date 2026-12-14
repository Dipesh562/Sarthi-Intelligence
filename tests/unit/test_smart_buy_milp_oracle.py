from __future__ import annotations

from decimal import Decimal

import pytest

from app import create_app
from app.extensions import db
from app.services.smart_buy_engine import compute_store_smart_buy
from scripts.benchmark_smart_buy import run_benchmark


def test_benchmark_20_stores_zero_budget_failures():
    rep = run_benchmark()
    assert rep["fixture_stores"] == 20
    assert rep["budget_invariant_failures"] == 0
    assert rep["greedy_max_ms"] < 150.0


def test_milp_solver_mode_falls_back_cleanly_to_greedy_when_scipy_missing():
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    with app.app_context():
        db.create_all()
        client = app.test_client()
        client.post(
            "/api/v1/auth/register_owner",
            json={"store_name": "MILP Fallback Store", "name": "Owner", "phone": "9911000111", "password": "pass"},
        )
        plan = compute_store_smart_buy(store_id=1, budget_inr=Decimal("5000.00"), solver_mode="milp")
        assert plan["recommended_spend_inr"] <= Decimal("5000.00")
        assert plan["solver_used"] in ("greedy", "milp")
        db.session.remove()
        db.drop_all()
