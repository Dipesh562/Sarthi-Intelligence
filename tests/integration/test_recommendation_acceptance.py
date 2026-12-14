from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app import create_app
from app.extensions import db
from app.models import CopilotRecommendation, Store


@pytest.fixture
def app():
    app_obj = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    with app_obj.app_context():
        db.create_all()
        yield app_obj
        db.session.remove()
        db.drop_all()


def test_recommendation_action_acceptance_and_cross_store_404(app):
    client = app.test_client()
    client.post(
        "/api/v1/auth/register_owner",
        json={"store_name": "Accept Store", "name": "Owner", "phone": "9966000111", "password": "pass"},
    )
    store2 = Store(name="Other Store", address="Solapur")
    db.session.add(store2)
    db.session.flush()

    rec1 = CopilotRecommendation(store_id=1, briefing_date=date(2026, 12, 13), action_type="REORDER_URGENT", priority_rank=1, rupee_impact=Decimal("500.00"), explanation_context={}, explanation_text="Rec 1")
    rec2 = CopilotRecommendation(store_id=1, briefing_date=date(2026, 12, 13), action_type="AVOID_DEAD_STOCK", priority_rank=2, rupee_impact=Decimal("700.00"), explanation_context={}, explanation_text="Rec 2")
    rec_other = CopilotRecommendation(store_id=store2.store_id, briefing_date=date(2026, 12, 13), action_type="MARGIN_ALERT", priority_rank=1, rupee_impact=Decimal("100.00"), explanation_context={}, explanation_text="Other")
    db.session.add_all([rec1, rec2, rec_other])
    db.session.commit()

    # Valid actions
    r1 = client.post(f"/api/v1/intelligence/recommendations/{rec1.id}/action", json={"action": "ACCEPTED"})
    assert r1.status_code == 200
    assert r1.get_json()["data"]["recommendation"]["merchant_action"] == "ACCEPTED"

    r2 = client.post(f"/api/v1/intelligence/recommendations/{rec2.id}/action", json={"action": "DISMISSED"})
    assert r2.status_code == 200
    assert Decimal(r2.get_json()["data"]["acceptance_summary"]["acceptance_rate_pct"]) == Decimal("50.00")

    # Invalid action -> 422
    assert client.post(f"/api/v1/intelligence/recommendations/{rec1.id}/action", json={"action": "BOGUS"}).status_code == 422

    # Cross-store rec ID -> 404 (R-6)
    assert client.post(f"/api/v1/intelligence/recommendations/{rec_other.id}/action", json={"action": "ACCEPTED"}).status_code == 404
