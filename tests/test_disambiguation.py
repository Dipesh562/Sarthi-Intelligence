import pytest
from decimal import Decimal
import json
from app import create_app
from app.extensions import db
from app.models import Store, User, Product, Inventory, Customer, DraftBill, ChatSession
from app.services.chat_disambiguation import (
    resolve_pronouns,
    post_check_update_ambiguity,
    _same_target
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

    session = ChatSession(
        session_id="sess_disam_1",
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

def test_pronoun_resolution_customer_last(seed_store):
    session = seed_store["session"]
    c1 = seed_store["c1"]
    session.last_referenced_customer_id = c1.customer_id
    db.session.commit()

    action_items = [
        {"tool": "tool_manage_khata", "params": {"customer_name": "last", "amount": 200, "type": "payment"}}
    ]

    resolved, clar = resolve_pronouns(action_items, session)
    assert clar is None
    assert resolved[0]["params"]["customer_name"] == "Anil Sharma"
    assert resolved[0]["resolved_customer_id"] == c1.customer_id

def test_pronoun_resolution_missing_customer_clarification(seed_store):
    session = seed_store["session"]
    session.last_referenced_customer_id = None
    db.session.commit()

    action_items = [
        {"tool": "tool_manage_khata", "params": {"customer_name": "last", "amount": 200, "type": "payment"}}
    ]

    resolved, clar = resolve_pronouns(action_items, session)
    assert clar is not None
    assert clar["state"] == "awaiting_clarification"
    assert "Kiske khate me?" in clar["reply"]

def test_pronoun_resolution_product_last(seed_store):
    session = seed_store["session"]
    p1 = seed_store["p1"]
    session.last_referenced_product_id = p1.product_id
    db.session.commit()

    action_items = [
        {"tool": "tool_stock_query", "params": {"product_name": "last"}}
    ]

    resolved, clar = resolve_pronouns(action_items, session)
    assert clar is None
    assert resolved[0]["params"]["product_name"] == "Surf Excel 500g"
    assert resolved[0]["resolved_product_id"] == p1.product_id

def test_pronoun_resolution_missing_product_clarification(seed_store):
    session = seed_store["session"]
    session.last_referenced_product_id = None
    db.session.commit()

    action_items = [
        {"tool": "tool_stock_query", "params": {"product_name": "last"}}
    ]

    resolved, clar = resolve_pronouns(action_items, session)
    assert clar is not None
    assert clar["state"] == "awaiting_clarification"
    assert "Kaunse product ka?" in clar["reply"]

def test_disambiguation_cart_keywords_redirects_stock_to_cart(seed_store):
    session = seed_store["session"]
    action_items = [
        {"tool": "tool_manage_stock", "params": {"product_name": "Sugar", "value": 4.0}}
    ]
    utterance = "bill me 4 sugar kar do"

    updated, clar = post_check_update_ambiguity(action_items, utterance, session)
    assert clar is None
    assert updated[0]["tool"] == "tool_update_cart_item_quantity"
    assert updated[0]["params"]["quantity"] == 4.0
    assert "value" not in updated[0]["params"]

def test_disambiguation_stock_keywords_retains_stock(seed_store):
    session = seed_store["session"]
    action_items = [
        {"tool": "tool_manage_stock", "params": {"product_name": "Sugar", "value": 50.0}}
    ]
    utterance = "godown me sugar ka stock 50 kar do"

    updated, clar = post_check_update_ambiguity(action_items, utterance, session)
    assert clar is None
    assert updated[0]["tool"] == "tool_manage_stock"
    assert updated[0]["params"]["value"] == 50.0

def test_disambiguation_ambiguous_asks_clarification(seed_store):
    session = seed_store["session"]
    p2 = seed_store["p2"]

    # Active draft bill containing sugar
    draft = DraftBill(
        draft_bill_id="draft_ambig",
        store_id=seed_store["store"].store_id,
        line_items_json=json.dumps([{"product_id": p2.product_id, "name": p2.name, "quantity": 2.0}]),
        subtotal=Decimal('88.00'),
        total=Decimal('88.00')
    )
    db.session.add(draft)
    session.active_draft_bill_id = "draft_ambig"
    db.session.commit()

    action_items = [
        {"tool": "tool_manage_stock", "params": {"product_name": "Sugar", "value": 5.0}}
    ]
    # No keywords like 'bill' or 'godown'
    utterance = "sugar 5 kar do"

    updated, clar = post_check_update_ambiguity(action_items, utterance, session)
    assert clar is not None
    assert clar["state"] == "awaiting_clarification"
    assert "bill/cart me badalna chahte hain ya dukaan ke stock me" in clar["reply"]

def test_same_target_disambiguation():
    # 1. Cart tools exempt
    cart_a = {"tool": "tool_add_item_to_bill", "resolved_product_id": 1}
    cart_b = {"tool": "tool_add_item_to_bill", "resolved_product_id": 1}
    assert _same_target(cart_a, cart_b) is False

    # 2. Conflicting confirm tools with same resolved_product_id
    stock_a = {"tool": "tool_manage_stock", "resolved_product_id": 1}
    price_b = {"tool": "tool_set_price", "resolved_product_id": 1}
    assert _same_target(stock_a, price_b) is True

    # 3. Different resolved_product_id
    stock_c = {"tool": "tool_manage_stock", "resolved_product_id": 2}
    assert _same_target(stock_a, stock_c) is False
