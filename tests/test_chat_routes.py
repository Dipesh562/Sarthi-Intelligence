import pytest
import json
from datetime import datetime, timezone, timedelta
from app import create_app
from app.extensions import db
from app.models import Store, User, ChatSession

@pytest.fixture
def app():
    app = create_app({'TESTING': True, 'SQLALCHEMY_DATABASE_URI': 'sqlite:///:memory:'})
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()

@pytest.fixture
def client(app):
    return app.test_client()

@pytest.fixture
def auth_owner(client):
    # Register and login owner
    client.post('/api/v1/auth/register_owner', json={
        "store_name": "Test Kirana",
        "name": "Owner Test",
        "phone": "9111111111",
        "password": "pass"
    })
    client.post('/api/v1/auth/login', json={"phone": "9111111111", "password": "pass"})
    user = User.query.filter_by(phone="9111111111").first()
    from decimal import Decimal
    from app.models import Product, Inventory
    p = Product(store_id=user.store_id, name="Salt", normalized_name="salt", price=Decimal('20.0'), unit="packet")
    db.session.add(p)
    db.session.flush()
    inv = Inventory(product_id=p.product_id, quantity_on_hand=Decimal('10.0'))
    db.session.add(inv)
    db.session.commit()
    return user

def test_button_confirm_and_mismatch_409(client, auth_owner):
    # Setup session in awaiting_confirm
    session = ChatSession(
        session_id="sess_btn",
        store_id=auth_owner.store_id,
        user_id=auth_owner.user_id,
        state="awaiting_confirm",
        pending_id="pen_correct",
        pending_tool="tool_add_customer",  # low risk
        pending_params=json.dumps([{"tool": "tool_add_customer", "params": {"name": "Suresh"}}])
    )
    db.session.add(session)
    db.session.commit()

    # 1. Button mismatch -> 409 Conflict
    res_mismatch = client.post('/api/v1/chat/confirm', json={
        "session_id": "sess_btn",
        "pending_id": "pen_WRONG",
        "source": "button"
    })
    assert res_mismatch.status_code == 409
    assert res_mismatch.get_json()["error"] == "PENDING_ID_MISMATCH"

    # 2. Button match -> 200 Success
    res_match = client.post('/api/v1/chat/confirm', json={
        "session_id": "sess_btn",
        "pending_id": "pen_correct",
        "source": "button"
    })
    assert res_match.status_code == 200
    assert res_match.get_json()["status"] == "success"

def test_high_risk_voice_requires_wake_422(client, auth_owner):
    session = ChatSession(
        session_id="sess_risk",
        store_id=auth_owner.store_id,
        user_id=auth_owner.user_id,
        state="awaiting_confirm",
        pending_id="pen_risk_1",
        pending_tool="tool_manage_stock",  # HIGH RISK
        pending_params=json.dumps([{"tool": "tool_manage_stock", "params": {"product_name": "Salt", "value": 5}}])
    )
    db.session.add(session)
    db.session.commit()

    # Voice confirm WITHOUT wake phrase -> 422 Unprocessable Entity
    res_no_wake = client.post('/api/v1/chat/turn', json={
        "session_id": "sess_risk",
        "text": "haan",
        "source": "voice"
    })
    assert res_no_wake.status_code == 422
    assert res_no_wake.get_json()["error"] == "WAKE_PHRASE_REQUIRED_FOR_HIGH_RISK_VOICE"

    # Voice confirm WITH wake phrase ("hey chotu haan") -> 200 Success
    res_with_wake = client.post('/api/v1/chat/turn', json={
        "session_id": "sess_risk",
        "text": "hey chotu haan",
        "source": "voice"
    })
    assert res_with_wake.status_code == 200
    assert res_with_wake.get_json()["status"] == "success"

def test_high_risk_typed_text_allowed(client, auth_owner):
    session = ChatSession(
        session_id="sess_typed",
        store_id=auth_owner.store_id,
        user_id=auth_owner.user_id,
        state="awaiting_confirm",
        pending_id="pen_typed_1",
        pending_tool="tool_manage_stock",  # HIGH RISK
        pending_params=json.dumps([{"tool": "tool_manage_stock", "params": {"product_name": "Salt", "value": 5}}])
    )
    db.session.add(session)
    db.session.commit()

    # Typed text ('haan', source='text') is allowed for high risk
    res = client.post('/api/v1/chat/turn', json={
        "session_id": "sess_typed",
        "text": "haan",
        "source": "text"
    })
    assert res.status_code == 200
    assert res.get_json()["status"] == "success"

def test_pending_expiry_409(client, auth_owner):
    past_time = datetime.now(timezone.utc) - timedelta(minutes=1)
    session = ChatSession(
        session_id="sess_exp",
        store_id=auth_owner.store_id,
        user_id=auth_owner.user_id,
        state="awaiting_confirm",
        pending_id="pen_exp_1",
        pending_tool="tool_add_customer",
        pending_params=json.dumps([{"tool": "tool_add_customer", "params": {}}]),
        pending_expires_at=past_time
    )
    db.session.add(session)
    db.session.commit()

    res = client.post('/api/v1/chat/confirm', json={
        "session_id": "sess_exp",
        "pending_id": "pen_exp_1",
        "source": "button"
    })
    assert res.status_code == 409
    assert res.get_json()["error"] == "PENDING_EXPIRED"

def test_cancel_endpoint(client, auth_owner):
    session = ChatSession(
        session_id="sess_cancel",
        store_id=auth_owner.store_id,
        user_id=auth_owner.user_id,
        state="awaiting_confirm",
        pending_id="pen_can_1",
        pending_tool="tool_add_customer",
        pending_params="[]"
    )
    db.session.add(session)
    db.session.commit()

    res = client.post('/api/v1/chat/cancel', json={"session_id": "sess_cancel"})
    assert res.status_code == 200
    assert res.get_json()["status"] == "cancelled"

    reloaded = db.session.get(ChatSession, "sess_cancel")
    assert reloaded.state == "idle"
    assert reloaded.pending_id is None
