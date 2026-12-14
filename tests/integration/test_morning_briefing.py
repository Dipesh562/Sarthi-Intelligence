from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import pytest
from werkzeug.security import generate_password_hash

from app import create_app
from app.extensions import db
from app.models import (
    CopilotRecommendation,
    Customer,
    Inventory,
    InventoryMovement,
    KhataEntry,
    MarginAlert,
    Product,
    Store,
    Transaction,
    User,
)
from app.services.decision_engine import MAX_TTS_CHARS
from app.services.state_engine import IST_TZ, compute_daily_state_for_store


@pytest.fixture
def app():
    app_obj = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    with app_obj.app_context():
        db.create_all()
        yield app_obj
        db.session.remove()
        db.drop_all()


def test_morning_briefing_api_persistence_tts_fallback_and_rbac(app):
    client = app.test_client()
    client.post(
        "/api/v1/auth/register_owner",
        json={"store_name": "Copilot Store", "name": "Owner", "phone": "9822000111", "password": "pass"},
    )
    owner = User.query.filter_by(phone="9822000111").one()
    helper = User(store_id=1, name="Helper", phone="9822000222", password_hash=generate_password_hash("pass"), role="helper")
    store2 = Store(name="Isolated Store", address="Nashik")
    db.session.add_all([helper, store2])
    db.session.flush()

    # Seed empty store briefing first -> non-crashing concise response
    res_empty = client.get("/api/v1/intelligence/briefing?lang=hinglish&audio=false")
    assert res_empty.status_code == 200
    assert res_empty.get_json()["data"]["actions"] == []
    assert "theek hai" in res_empty.get_json()["data"]["tts_script"].lower()

    # Seed store 1 products, billing history (>=8 days), margin alert, overdue khata
    p1 = Product(store_id=1, name="Atta 5kg", normalized_name="atta 5kg", unit="bag", price=Decimal("250.00"), cost_price=Decimal("220.00"))
    p2 = Product(store_id=1, name="Dead Fancy Oil", normalized_name="dead fancy oil", unit="bottle", price=Decimal("300.00"), cost_price=Decimal("250.00"))
    p_other = Product(store_id=store2.store_id, name="Other Store Sugar", normalized_name="other store sugar", unit="kg", price=Decimal("40.00"), cost_price=Decimal("35.00"))
    c1 = Customer(store_id=1, name="Suresh", phone="9822000333")
    db.session.add_all([p1, p2, p_other, c1])
    db.session.flush()

    db.session.add_all([
        Inventory(product_id=p1.product_id, quantity_on_hand=Decimal("4.000"), low_stock_threshold=Decimal("5.000")),
        Inventory(product_id=p2.product_id, quantity_on_hand=Decimal("45.000"), low_stock_threshold=Decimal("2.000")),
        Inventory(product_id=p_other.product_id, quantity_on_hand=Decimal("0.000"), low_stock_threshold=Decimal("5.000")),
    ])

    today_ist = datetime.now(IST_TZ).date()
    for d_off in range(8, 0, -1):
        d_ist = today_ist - timedelta(days=d_off)
        ts = datetime(d_ist.year, d_ist.month, d_ist.day, 11, 0, tzinfo=IST_TZ).astimezone(timezone.utc)
        db.session.add(Transaction(store_id=1, invoice_number=f"INV-B-{d_off}", total=Decimal("800.00"), payment_status="paid", created_by_user_id=owner.user_id, created_at=ts))
        db.session.add(InventoryMovement(store_id=1, product_id=p1.product_id, movement_type="SALE", quantity=Decimal("-4.000"), previous_stock=Decimal("20.000"), new_stock=Decimal("16.000"), created_at=ts))
        db.session.add(InventoryMovement(store_id=1, product_id=p2.product_id, movement_type="SALE", quantity=Decimal("-1.000"), previous_stock=Decimal("50.000"), new_stock=Decimal("49.000"), created_at=ts))

    old_credit_ts = datetime.now(timezone.utc) - timedelta(days=20)
    db.session.add(KhataEntry(store_id=1, customer_id=c1.customer_id, amount=Decimal("900.00"), type="credit", recorded_by_user_id=owner.user_id, created_at=old_credit_ts))
    db.session.add(MarginAlert(store_id=1, product_id=p1.product_id, old_cost_price=Decimal("200.00"), new_cost_price=Decimal("220.00"), selling_price=Decimal("250.00"), old_margin_pct=Decimal("20.00"), new_margin_pct=Decimal("12.00"), suggested_selling_price=Decimal("275.00"), status="OPEN"))
    db.session.commit()

    for d_off in range(8, 0, -1):
        compute_daily_state_for_store(1, target_date=today_ist - timedelta(days=d_off))

    # Sarvam TTS mocked as down -> must gracefully degrade to native_speech while returning 200 OK
    with patch("app.services.sarvam_tts_client.SarvamTTSClient.synthesize_speech", side_effect=RuntimeError("Sarvam 503")):
        res = client.get(f"/api/v1/intelligence/briefing?lang=hi&as_of_date={(today_ist - timedelta(days=1)).isoformat()}")
    assert res.status_code == 200
    body = res.get_json()["data"]
    assert 3 <= len(body["actions"]) <= 5
    action_types = {a["action_type"] for a in body["actions"]}
    assert {"REORDER_URGENT", "AVOID_DEAD_STOCK", "KHATA_OVERDUE", "MARGIN_ALERT"}.issubset(action_types)
    assert all("Other Store Sugar" not in a["explanation_text"] for a in body["actions"])
    assert body["tts_provider"] == "native_speech"
    assert body["tts_audio_base64"] is None
    assert len(body["tts_script"]) <= MAX_TTS_CHARS
    assert CopilotRecommendation.query.filter_by(store_id=1).count() == len(body["actions"])

    # Mark one recommendation ACCEPTED -> repeat briefing call must NOT overwrite acted row
    first_rec = CopilotRecommendation.query.filter_by(store_id=1).first()
    first_rec.merchant_action = "ACCEPTED"
    db.session.commit()

    res_repeat = client.get(f"/api/v1/intelligence/briefing?lang=hi&as_of_date={(today_ist - timedelta(days=1)).isoformat()}&audio=false")
    assert res_repeat.status_code == 200
    db.session.refresh(first_rec)
    assert first_rec.merchant_action == "ACCEPTED"

    # Feature flag kill-switch
    monkeypatch_flag = app.config.get("ENABLE_COPILOT_BRIEFING")
    from config import Config
    prev_flag = Config.ENABLE_COPILOT_BRIEFING
    try:
        Config.ENABLE_COPILOT_BRIEFING = False
        assert client.get("/api/v1/intelligence/briefing").status_code == 404
    finally:
        Config.ENABLE_COPILOT_BRIEFING = prev_flag

    # Helper gets 403
    client.post("/api/v1/auth/logout")
    client.post("/api/v1/auth/login", json={"phone": "9822000222", "password": "pass"})
    assert client.get("/api/v1/intelligence/briefing").status_code == 403

    # PWA Morning Copilot card and native TTS fallback exist in index.html
    html = Path("app/templates/index.html").read_text(encoding="utf-8")
    assert "copilot-briefing-card" in html
    assert "playMorningBriefing" in html
    assert "speakTextNative" in html
