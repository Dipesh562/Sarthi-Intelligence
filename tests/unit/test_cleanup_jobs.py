from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app import create_app
from app.cli import cleanup_expired_records
from app.extensions import db
from app.models import DraftBill, DraftBillUndoLog, IdempotencyKey, Store


@pytest.fixture
def cli_app():
    app_obj = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    with app_obj.app_context():
        db.create_all()
        store = Store(name="Cleanup Store")
        db.session.add(store)
        db.session.commit()
        yield app_obj
        db.session.remove()
        db.drop_all()


def test_cleanup_preserves_old_but_recently_updated_drafts_c8(cli_app):
    now = datetime.now(timezone.utc)
    store = Store.query.first()

    # Draft 1: created 30h ago, updated 1h ago -> active multi-turn cart, MUST survive
    active_draft = DraftBill(
        draft_bill_id=f"active_{uuid.uuid4().hex[:8]}",
        store_id=store.store_id,
        line_items_json="[]",
        subtotal=Decimal("0.00"),
        total=Decimal("0.00"),
        created_at=now - timedelta(hours=30),
        updated_at=now - timedelta(hours=1),
    )
    # Draft 2: created 30h ago, updated 25h ago -> stale, MUST be purged (+ undo log)
    stale_draft = DraftBill(
        draft_bill_id=f"stale_{uuid.uuid4().hex[:8]}",
        store_id=store.store_id,
        line_items_json="[]",
        subtotal=Decimal("0.00"),
        total=Decimal("0.00"),
        created_at=now - timedelta(hours=30),
        updated_at=now - timedelta(hours=25),
    )
    db.session.add_all([active_draft, stale_draft])
    db.session.flush()

    stale_undo = DraftBillUndoLog(
        turn_id="turn_stale",
        draft_bill_id=stale_draft.draft_bill_id,
        store_id=store.store_id,
        action_label="add_item",
        line_items_json="[]",
        after_hash="abc",
        created_at=now - timedelta(hours=25),
    )
    expired_idem = IdempotencyKey(
        store_id=store.store_id,
        idempotency_key="old-key",
        endpoint="/api/v1/billing/confirm",
        request_hash="h1",
        response_status=200,
        response_body="{}",
        created_at=now - timedelta(hours=30),
        expires_at=now - timedelta(hours=2),
    )
    fresh_idem = IdempotencyKey(
        store_id=store.store_id,
        idempotency_key="fresh-key",
        endpoint="/api/v1/billing/confirm",
        request_hash="h2",
        response_status=200,
        response_body="{}",
        created_at=now - timedelta(hours=1),
        expires_at=now + timedelta(hours=23),
    )
    db.session.add_all([stale_undo, expired_idem, fresh_idem])
    db.session.commit()
    active_id = active_draft.draft_bill_id
    stale_id = stale_draft.draft_bill_id

    summary = cleanup_expired_records(now=now)
    assert summary["deleted_drafts"] == 1
    assert summary["deleted_idempotency_keys"] == 1

    assert db.session.get(DraftBill, active_id) is not None
    assert db.session.get(DraftBill, stale_id) is None
    assert DraftBillUndoLog.query.count() == 0
    assert IdempotencyKey.query.filter_by(idempotency_key="old-key").first() is None
    assert IdempotencyKey.query.filter_by(idempotency_key="fresh-key").first() is not None


def test_flask_jobs_cleanup_cli_command(cli_app):
    runner = cli_app.test_cli_runner()
    res = runner.invoke(args=["jobs", "cleanup-expired"])
    assert res.exit_code == 0
    assert "Cleanup complete:" in res.output
