import pytest
from decimal import Decimal
import json
from app import create_app
from app.extensions import db
from app.models import Store, User, Product, Inventory, Customer, DraftBill, ChatSession, ChatActionLog
from app.services.chat_disambiguation import process_multi_action_turn
from app.services.chat_executor import execute_pending_actions

@pytest.fixture
def app():
    app = create_app({'TESTING': True, 'SQLALCHEMY_DATABASE_URI': 'sqlite:///:memory:'})
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()

@pytest.fixture
def seed_store(app):
    store = Store(name="Kisan Kirana", language_pref="hi-en")
    db.session.add(store)
    db.session.flush()

    owner = User(name="Ramesh Owner", phone="9888888888", password_hash="h", role="owner", store_id=store.store_id)
    db.session.add(owner)
    db.session.flush()

    p1 = Product(
        store_id=store.store_id, name="Surf Excel 500g", normalized_name="surf excel 500g",
        unit="packet", price=Decimal('60.00'), cost_price=Decimal('50.00')
    )
    p2 = Product(
        store_id=store.store_id, name="Sugar M-30", normalized_name="sugar m 30",
        unit="kg", price=Decimal('44.00'), cost_price=Decimal('40.00')
    )
    c1 = Customer(store_id=store.store_id, name="Anil Sharma", phone="9876543210")
    db.session.add_all([p1, p2, c1])
    db.session.flush()

    inv1 = Inventory(product_id=p1.product_id, quantity_on_hand=Decimal('20.0'))
    inv2 = Inventory(product_id=p2.product_id, quantity_on_hand=Decimal('50.0'))
    db.session.add_all([inv1, inv2])

    session = ChatSession(
        session_id="sess_multi_1",
        store_id=store.store_id,
        user_id=owner.user_id,
        language="hi",
        state="idle"
    )
    db.session.add(session)
    db.session.commit()

    return {
        "store": store,
        "owner": owner,
        "p1": p1,
        "p2": p2,
        "c1": c1,
        "session": session
    }

def test_multi_action_immediate_cart_edits(seed_store):
    session = seed_store["session"]
    actions = [
        {"tool": "tool_add_item_to_bill", "params": {"items": [{"name": "Surf Excel", "quantity": 2}]}},
        {"tool": "tool_add_item_to_bill", "params": {"items": [{"name": "Sugar", "quantity": 1}]}},
    ]

    payload, status_code = process_multi_action_turn(
        action_items=actions,
        session=session,
        user_role="owner",
        raw_text="2 surf excel aur 1 sugar add karo"
    )
    assert status_code == 200
    assert payload["status"] == "success"
    assert len(payload["results"]) == 2
    assert session.active_draft_bill_id is not None

    draft = DraftBill.query.filter_by(draft_bill_id=session.active_draft_bill_id).first()
    items = json.loads(draft.line_items_json)
    assert len(items) == 2

def test_multi_action_cart_plus_confirm_bundled_proposal(seed_store):
    session = seed_store["session"]
    p2 = seed_store["p2"]
    actions = [
        {"tool": "tool_add_item_to_bill", "params": {"items": [{"name": "Surf Excel", "quantity": 1}]}},
        {"tool": "tool_set_price", "params": {"product_name": p2.name, "new_price": 52.0}},
    ]

    payload, status_code = process_multi_action_turn(
        action_items=actions,
        session=session,
        user_role="owner",
        raw_text="1 surf excel add karo aur sugar ka price 52 kar do"
    )
    assert status_code == 200
    assert payload["status"] == "awaiting_confirm"
    assert session.state == "awaiting_confirm"
    assert session.pending_id is not None
    # Cart edit was executed immediately
    assert len(payload["immediate_results"]) == 1
    # Price change is waiting confirmation
    assert len(payload["card"]["actions"]) == 1
    assert payload["card"]["actions"][0]["tool"] == "tool_set_price"

def test_multi_action_conflicting_confirm_targets(seed_store):
    session = seed_store["session"]
    p1 = seed_store["p1"]
    # Same product in both confirm tools
    actions = [
        {"tool": "tool_manage_stock", "params": {"product_name": p1.name, "mode": "set", "value": 10}, "resolved_product_id": p1.product_id},
        {"tool": "tool_set_price", "params": {"product_name": p1.name, "new_price": 80}, "resolved_product_id": p1.product_id},
    ]

    payload, status_code = process_multi_action_turn(
        action_items=actions,
        session=session,
        user_role="owner",
        raw_text="surf excel ka stock 10 aur price 80 kar do"
    )
    assert status_code == 200
    assert payload.get("state") == "awaiting_clarification"
    assert "do alag changes nahi ho sakte" in payload.get("reply")

def test_multi_action_execution_stops_at_first_failure(seed_store):
    session = seed_store["session"]
    store_id = seed_store["store"].store_id
    owner_id = seed_store["owner"].user_id
    p1 = seed_store["p1"]

    # Pending actions: 1st valid, 2nd invalid (product doesn't exist)
    actions = [
        {"tool": "tool_manage_stock", "params": {"product_name": p1.name, "mode": "set", "value": 30.0}},
        {"tool": "tool_manage_stock", "params": {"product_name": "Ghost Product", "mode": "set", "value": 10.0}}
    ]

    session.state = "awaiting_confirm"
    session.pending_id = "pen_partial_test"
    session.pending_params = json.dumps(actions)
    db.session.commit()

    payload, code = execute_pending_actions(
        session_id=session.session_id,
        incoming_pending_id="pen_partial_test",
        source="button",
        raw_text=None,
        store_id=store_id,
        user_id=owner_id,
        user_role="owner"
    )

    assert code == 200
    assert payload["status"] == "partial_failure"
    assert len(payload["succeeded"]) == 1
    assert payload["succeeded"][0]["tool"] == "tool_manage_stock"
    assert payload["failed"]["tool"] == "tool_manage_stock"
    assert payload["failed"]["index"] == 1
    assert "Ghost Product" in payload["failed"]["error"]

    # Verify log rows: 1st success, 2nd failed
    logs = ChatActionLog.query.filter_by(session_id=session.session_id).order_by(ChatActionLog.log_id.asc()).all()
    assert len(logs) == 2
    assert logs[0].status == "success"
    assert logs[1].status == "failed"
