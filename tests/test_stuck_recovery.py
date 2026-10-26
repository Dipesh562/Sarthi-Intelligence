import pytest
import json
from unittest.mock import patch
from app import create_app
from app.extensions import db
from app.models import Store, User, ChatSession, ChatActionLog, BillingIdempotency
from app.services.chat_executor import recover_stuck_session, execute_pending_actions

@pytest.fixture
def app():
    app = create_app({'TESTING': True, 'SQLALCHEMY_DATABASE_URI': 'sqlite:///:memory:'})
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()

@pytest.fixture
def store_and_owner(app):
    store = Store(name="Kisan Store", language_pref="hi")
    db.session.add(store)
    db.session.flush()

    owner = User(name="Owner", phone="9111111111", password_hash="h", role="owner", store_id=store.store_id)
    db.session.add(owner)
    db.session.commit()
    return store, owner

def test_recovery_engine_committed(app, store_and_owner):
    store, owner = store_and_owner

    session = ChatSession(
        session_id="sess_stuck_1",
        store_id=store.store_id,
        user_id=owner.user_id,
        state="executing",
        pending_id="pen_committed"
    )
    db.session.add(session)
    db.session.flush()

    action_key = "pen_committed:0:tool_confirm_bill"
    log = ChatActionLog(
        action_key=action_key,
        turn_id="turn_1",
        session_id=session.session_id,
        store_id=store.store_id,
        tool_name="tool_confirm_bill",
        params_json="{}",
        status="started"
    )
    db.session.add(log)

    # Simulate engine committing externally
    cache_key = f"{store.store_id}:{action_key}"
    idem = BillingIdempotency(
        cache_key=cache_key,
        response_json=json.dumps({"invoice_number": "INV-001", "total": 100.0})
    )
    db.session.add(idem)
    db.session.commit()

    # Run recovery
    recover_stuck_session(session)

    # Verify log reconciled to success and session state to idle
    reloaded_session = db.session.get(ChatSession, "sess_stuck_1")
    reloaded_log = db.session.get(ChatActionLog, log.log_id)

    assert reloaded_session.state == "idle"
    assert reloaded_log.status == "success"
    assert "INV-001" in reloaded_log.result_json

def test_recovery_engine_uncommitted(app, store_and_owner):
    store, owner = store_and_owner

    session = ChatSession(
        session_id="sess_stuck_2",
        store_id=store.store_id,
        user_id=owner.user_id,
        state="executing",
        pending_id="pen_uncommitted"
    )
    db.session.add(session)
    db.session.flush()

    action_key = "pen_uncommitted:0:tool_set_price"
    log = ChatActionLog(
        action_key=action_key,
        turn_id="turn_2",
        session_id=session.session_id,
        store_id=store.store_id,
        tool_name="tool_set_price",
        params_json="{}",
        status="started"
    )
    db.session.add(log)
    db.session.commit()

    # Run recovery
    recover_stuck_session(session)

    reloaded_session = db.session.get(ChatSession, "sess_stuck_2")
    reloaded_log = db.session.get(ChatActionLog, log.log_id)

    assert reloaded_session.state == "idle"
    assert reloaded_log.status == "failed"

def test_execute_pending_rollback_in_except(app, store_and_owner):
    store, owner = store_and_owner

    # Multi-action list: item 1 succeeds, item 2 fails
    actions = [
        {"tool": "tool_add_customer", "params": {"name": "Test1"}},
        {"tool": "tool_manage_stock", "params": {"product_name": "NonExistent"}}
    ]

    session = ChatSession(
        session_id="sess_fail",
        store_id=store.store_id,
        user_id=owner.user_id,
        state="awaiting_confirm",
        pending_id="pen_fail_1",
        pending_tool="multi_action",
        pending_params=json.dumps(actions)
    )
    db.session.add(session)
    db.session.commit()

    # Mock tool_manage_stock to raise an exception
    with patch('app.services.chat_tools.ToolRouter.execute') as mock_exec:
        def side_effect(tool_name, *args, **kwargs):
            if tool_name == 'tool_manage_stock':
                raise ValueError("Database constraint error during stock update")
            return {"status": "ok", "customer_id": 99}

        mock_exec.side_effect = side_effect

        payload, status_code = execute_pending_actions(
            session_id=session.session_id,
            incoming_pending_id=session.pending_id,
            source="button",
            raw_text=None,
            store_id=store.store_id,
            user_id=owner.user_id,
            user_role=owner.role
        )

        assert status_code == 200
        assert payload["status"] == "partial_failure"
        assert len(payload["succeeded"]) == 1
        assert payload["failed"]["tool"] == "tool_manage_stock"

        # Verify session state reset to idle
        reloaded = db.session.get(ChatSession, session.session_id)
        assert reloaded.state == "idle"
        assert reloaded.pending_id is None
