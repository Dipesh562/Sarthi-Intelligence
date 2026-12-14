from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from werkzeug.security import generate_password_hash

from app import create_app
from app.cli import redact_old_pii
from app.extensions import db
from app.models import ChatActionLog, ChatSession, ChatTurn, Customer, Inventory, InventoryMovement, Product, User, VoiceSession
from scripts.backup_restore_drill import run_sqlite_backup_drill


def test_pii_redaction_health_metrics_and_sqlite_backup_drill(tmp_path: Path):
    db_file = tmp_path / "drill.db"
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}"})
    with app.app_context():
        db.create_all()
        client = app.test_client()
        client.post(
            "/api/v1/auth/register_owner",
            json={"store_name": "Ops Store", "name": "Owner", "phone": "9999000111", "password": "pass"},
        )
        owner = User.query.filter_by(phone="9999000111").one()
        helper = User(store_id=1, name="Helper", phone="9999000222", password_hash=generate_password_hash("pass"), role="helper")
        cust = Customer(store_id=1, name="Raju", phone="9876543210")
        p = Product(store_id=1, name="Basmati 1kg", normalized_name="basmati 1kg", unit="kg", price=Decimal("120.00"), cost_price=Decimal("95.00"))
        db.session.add_all([helper, cust, p])
        db.session.flush()
        db.session.add(Inventory(product_id=p.product_id, quantity_on_hand=Decimal("15.000"), low_stock_threshold=Decimal("5.000")))
        db.session.add(InventoryMovement(store_id=1, product_id=p.product_id, movement_type="STOCK_IN", quantity=Decimal("15.000"), previous_stock=Decimal("0.000"), new_stock=Decimal("15.000"), unit_cost_price=Decimal("95.00")))

        old_ts = (datetime.now(timezone.utc) - timedelta(days=45)).replace(tzinfo=None)
        new_ts = (datetime.now(timezone.utc) - timedelta(days=5)).replace(tzinfo=None)

        cs = ChatSession(session_id="sess-pii-1", store_id=1, user_id=owner.user_id)
        db.session.add(cs)
        db.session.flush()

        vs_old = VoiceSession(store_id=1, user_id=owner.user_id, transcript="Raju 9876543210 ko bill bhejo", needed_clarification=False, created_at=old_ts)
        vs_new = VoiceSession(store_id=1, user_id=owner.user_id, transcript="Call +91 9123456789 today", needed_clarification=True, created_at=new_ts)
        ct_old = ChatTurn(turn_id="t-old", session_id=cs.session_id, user_message="Phone 9876543210 balance", bot_reply="Sent to 9876543210", source="text", turn_status="ok", created_at=old_ts)
        ct_new = ChatTurn(turn_id="t-new", session_id=cs.session_id, user_message="Phone 9123456789 balance", bot_reply="OK", source="text", turn_status="degraded", created_at=new_ts)
        ca_old = ChatActionLog(action_key="ak-old", turn_id="t-old", session_id=cs.session_id, store_id=1, tool_name="tool_send_receipt", params_json='{"phone":"9876543210"}', result_json='{"sent":"9876543210"}', status="success", created_at=old_ts)
        db.session.add_all([vs_old, vs_new, ct_old, ct_new, ca_old])
        db.session.commit()

        # Run PII redaction (>30 days)
        summary = redact_old_pii(cutoff_days=30)
        assert summary["voice_sessions_redacted"] == 1
        assert summary["chat_turns_redacted"] == 1
        assert summary["chat_action_logs_redacted"] == 1

        db.session.refresh(vs_old)
        db.session.refresh(vs_new)
        db.session.refresh(ct_old)
        db.session.refresh(ct_new)
        db.session.refresh(ca_old)
        db.session.refresh(cust)

        assert "9876543210" not in vs_old.transcript and "[PHONE_REDACTED]" in vs_old.transcript
        assert "9123456789" in vs_new.transcript  # recent preserved
        assert "[PHONE_REDACTED]" in ct_old.user_message and "[PHONE_REDACTED]" in ct_old.bot_reply
        assert "9123456789" in ct_new.user_message
        assert "[PHONE_REDACTED]" in ca_old.params_json and "[PHONE_REDACTED]" in ca_old.result_json
        assert cust.phone == "9876543210"  # Customer accounting record preserved untouched

        # Health Metrics endpoint
        hm = client.get("/api/v1/health/metrics")
        assert hm.status_code == 200
        hdata = hm.get_json()["data"]
        assert hdata["voice_sessions_total"] == 2
        assert Decimal(hdata["voice_clarification_rate_pct"]) == Decimal("50.00")
        assert Decimal(hdata["llm_degraded_rate_pct"]) == Decimal("50.00")
        assert hdata["ledger_reconciled"] is True

        # Helper -> 403
        client.post("/api/v1/auth/logout")
        client.post("/api/v1/auth/login", json={"phone": "9999000222", "password": "pass"})
        assert client.get("/api/v1/health/metrics").status_code == 403

        db.session.remove()
        db.engine.dispose()

    # Backup & restore drill against restored SQLite copy -> reconciled True
    drill_res = run_sqlite_backup_drill(str(db_file))
    assert drill_res["stores_checked"] == 1
    assert drill_res["all_reconciled"] is True
