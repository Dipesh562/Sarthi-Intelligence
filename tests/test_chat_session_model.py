import pytest
from datetime import datetime, timezone, timedelta
import json
from decimal import Decimal
from app import create_app
from app.extensions import db
from app.models import (
    Store, User, Product, DraftBill,
    ChatSession, ChatTurn, ChatActionLog, PriceChangeLog, DraftBillUndoLog
)

@pytest.fixture
def app():
    app = create_app({'TESTING': True, 'SQLALCHEMY_DATABASE_URI': 'sqlite:///:memory:'})
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()

@pytest.fixture
def test_data(app):
    store = Store(name="Test Store", language_pref="hi-en")
    db.session.add(store)
    db.session.flush()

    user = User(
        name="Test Owner",
        phone="9999999999",
        password_hash="hash",
        role="owner",
        store_id=store.store_id
    )
    db.session.add(user)
    db.session.flush()

    product = Product(
        store_id=store.store_id,
        name="Tata Salt",
        normalized_name="tata salt",
        unit="packet",
        price=Decimal('28.00')
    )
    db.session.add(product)
    db.session.commit()

    return {"store": store, "user": user, "product": product}

def test_chat_session_lifecycle(app, test_data):
    store = test_data["store"]
    user = test_data["user"]

    session = ChatSession(
        session_id="sess_123",
        store_id=store.store_id,
        user_id=user.user_id,
        language="hi",
        state="idle",
        history_json=json.dumps([{"role": "user", "content": "namaste"}])
    )
    db.session.add(session)
    db.session.commit()

    loaded = db.session.get(ChatSession, "sess_123")
    assert loaded is not None
    assert loaded.state == "idle"
    assert loaded.store_id == store.store_id
    assert len(loaded.to_dict()["history"]) == 1

    # State update to awaiting_confirm
    loaded.state = "awaiting_confirm"
    loaded.pending_id = "pen_abc"
    loaded.pending_tool = "tool_manage_stock"
    loaded.pending_params = json.dumps({"product_name": "Tata Salt", "mode": "add", "value": 10})
    loaded.pending_expires_at = datetime.now(timezone.utc) + timedelta(minutes=5)
    db.session.commit()

    reloaded = db.session.get(ChatSession, "sess_123")
    assert reloaded.state == "awaiting_confirm"
    assert reloaded.pending_id == "pen_abc"
    assert reloaded.to_dict()["pending_params"]["value"] == 10

def test_chat_turn_logging(app, test_data):
    store = test_data["store"]
    user = test_data["user"]

    session = ChatSession(
        session_id="sess_turn",
        store_id=store.store_id,
        user_id=user.user_id,
    )
    db.session.add(session)
    db.session.commit()

    turn = ChatTurn(
        turn_id="turn_001",
        session_id=session.session_id,
        user_message="sugar ka rate batao",
        bot_reply="Sugar Rs 46 per kg hai.",
        source="text",
        turn_status="ok",
        tool_calls_json=json.dumps([{"tool": "tool_stock_query"}])
    )
    db.session.add(turn)
    db.session.commit()

    loaded_turn = db.session.get(ChatTurn, "turn_001")
    assert loaded_turn.bot_reply == "Sugar Rs 46 per kg hai."
    assert loaded_turn.source == "text"
    assert loaded_turn.to_dict()["tool_calls"][0]["tool"] == "tool_stock_query"

def test_chat_action_log_and_cascade(app, test_data):
    store = test_data["store"]
    user = test_data["user"]

    session = ChatSession(
        session_id="sess_action",
        store_id=store.store_id,
        user_id=user.user_id,
    )
    db.session.add(session)
    db.session.commit()

    action = ChatActionLog(
        action_key="pen_123:0:tool_set_price",
        turn_id="turn_123",
        session_id=session.session_id,
        store_id=store.store_id,
        tool_name="tool_set_price",
        params_json=json.dumps({"product_name": "Tata Salt", "new_price": 30.0}),
        status="started"
    )
    db.session.add(action)
    db.session.commit()

    loaded_action = ChatActionLog.query.filter_by(action_key="pen_123:0:tool_set_price").first()
    assert loaded_action.status == "started"
    assert loaded_action.log_id is not None

    # Update to success
    loaded_action.status = "success"
    loaded_action.result_json = json.dumps({"success": True})
    db.session.commit()

    assert db.session.get(ChatActionLog, loaded_action.log_id).status == "success"

def test_price_change_log(app, test_data):
    store = test_data["store"]
    user = test_data["user"]
    product = test_data["product"]

    pcl = PriceChangeLog(
        store_id=store.store_id,
        product_id=product.product_id,
        old_price=Decimal('28.00'),
        new_price=Decimal('30.00'),
        changed_by_user_id=user.user_id
    )
    db.session.add(pcl)
    db.session.commit()

    loaded = db.session.get(PriceChangeLog, pcl.id)
    assert loaded.old_price == Decimal('28.00')
    assert loaded.new_price == Decimal('30.00')

def test_draft_undo_log_cascade_on_draft_delete(app, test_data):
    store = test_data["store"]

    draft = DraftBill(
        draft_bill_id="draft_abc",
        store_id=store.store_id,
        line_items_json=json.dumps([{"product_id": 1, "name": "Tata Salt", "quantity": 1, "line_total": 28.0}]),
        subtotal=Decimal('28.00'),
        total=Decimal('28.00')
    )
    db.session.add(draft)
    db.session.commit()

    undo_entry = DraftBillUndoLog(
        turn_id="turn_draft_01",
        draft_bill_id=draft.draft_bill_id,
        store_id=store.store_id,
        action_label="add_item",
        line_items_json="[]",
        after_hash="hash_123"
    )
    draft.undo_logs.append(undo_entry)
    db.session.commit()

    assert DraftBillUndoLog.query.filter_by(draft_bill_id="draft_abc").count() == 1

    # Simulate BillingEngine.confirm_bill deleting the draft
    db.session.delete(draft)
    db.session.commit()

    # Verify undo entries for that draft are cleaned up
    assert DraftBillUndoLog.query.filter_by(draft_bill_id="draft_abc").count() == 0
