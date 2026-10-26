import pytest
from decimal import Decimal
import json
from app import create_app
from app.extensions import db
from app.models import (
    Store, User, Product, Inventory, Customer, Transaction,
    TransactionItem, DraftBill, ChatSession, KhataEntry
)
from app.services.chat_cart_engine import ChatCartEngine
from app.services.chat_tools import ToolRouter
from app.services.chat_fast_matcher import match_local_fast_intent
from app.services.chat_disambiguation import process_multi_action_turn
from app.services.khata_engine import KhataEngine
from app.services.gemini_limiter import RoleForbiddenError

@pytest.fixture
def app():
    app = create_app({'TESTING': True, 'SQLALCHEMY_DATABASE_URI': 'sqlite:///:memory:'})
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()

@pytest.fixture
def seed_environment(app):
    # Store 1
    s1 = Store(name="Kisan Kirana 1", language_pref="hi")
    s2 = Store(name="Kisan Kirana 2", language_pref="hi")
    db.session.add_all([s1, s2])
    db.session.flush()

    # Users
    u1_owner = User(name="Owner 1", phone="9111111111", password_hash="h", role="owner", store_id=s1.store_id)
    u1_helper = User(name="Helper 1", phone="9222222222", password_hash="h", role="helper", store_id=s1.store_id)
    u2_owner = User(name="Owner 2", phone="9333333333", password_hash="h", role="owner", store_id=s2.store_id)
    db.session.add_all([u1_owner, u1_helper, u2_owner])
    db.session.flush()

    # Products for Store 1
    p_maggi = Product(store_id=s1.store_id, name="Maggi Masala Noodles 70g", normalized_name="maggi masala noodles 70g", unit="packet", price=Decimal('14.00'), cost_price=Decimal('12.00'))
    p_maggi_atta = Product(store_id=s1.store_id, name="Maggi Atta Noodles 72g", normalized_name="maggi atta noodles 72g", unit="packet", price=Decimal('25.00'), cost_price=Decimal('20.00'))
    p_oil = Product(store_id=s1.store_id, name="Fortune Oil 1L", normalized_name="fortune oil 1l", unit="packet", price=Decimal('140.00'), cost_price=Decimal('125.00'))
    p_sugar = Product(store_id=s1.store_id, name="Sugar M-30", normalized_name="sugar m 30", unit="kg", price=Decimal('44.00'), cost_price=Decimal('40.00'))
    db.session.add_all([p_maggi, p_maggi_atta, p_oil, p_sugar])

    # Customers for Store 1
    c_suresh = Customer(store_id=s1.store_id, name="Suresh", phone="9888800001")
    c_aditya = Customer(store_id=s1.store_id, name="Aditya", phone="9888800002")
    c_rahul = Customer(store_id=s1.store_id, name="Rahul", phone="9888800003")
    c_ramesh = Customer(store_id=s1.store_id, name="Ramesh", phone="9888800004")
    db.session.add_all([c_suresh, c_aditya, c_rahul, c_ramesh])

    # Customer for Store 2 (isolation check)
    c_store2 = Customer(store_id=s2.store_id, name="Store2 Customer", phone="9888800099")
    db.session.add(c_store2)
    db.session.flush()

    # Khata entries for Store 1
    # Suresh: credit 3000, payment 600 -> balance 2400
    KhataEngine.add_credit_entry(c_suresh.customer_id, s1.store_id, u1_owner.user_id, Decimal('3000.00'))
    KhataEngine.add_payment_entry(c_suresh.customer_id, s1.store_id, u1_owner.user_id, Decimal('600.00'))

    # Aditya: credit 1200, payment 144 -> balance 1056
    KhataEngine.add_credit_entry(c_aditya.customer_id, s1.store_id, u1_owner.user_id, Decimal('1200.00'))
    KhataEngine.add_payment_entry(c_aditya.customer_id, s1.store_id, u1_owner.user_id, Decimal('144.00'))

    # Rahul: credit 500, payment 124 -> balance 376
    KhataEngine.add_credit_entry(c_rahul.customer_id, s1.store_id, u1_owner.user_id, Decimal('500.00'))
    KhataEngine.add_payment_entry(c_rahul.customer_id, s1.store_id, u1_owner.user_id, Decimal('124.00'))

    # Ramesh: balance 0 (credit 500, payment 500)
    KhataEngine.add_credit_entry(c_ramesh.customer_id, s1.store_id, u1_owner.user_id, Decimal('500.00'))
    KhataEngine.add_payment_entry(c_ramesh.customer_id, s1.store_id, u1_owner.user_id, Decimal('500.00'))

    # Store 2 customer: credit 10000
    KhataEngine.add_credit_entry(c_store2.customer_id, s2.store_id, u2_owner.user_id, Decimal('10000.00'))

    db.session.commit()

    return {
        "s1": s1, "s2": s2,
        "u1_owner": u1_owner, "u1_helper": u1_helper, "u2_owner": u2_owner,
        "p_maggi": p_maggi, "p_maggi_atta": p_maggi_atta, "p_oil": p_oil, "p_sugar": p_sugar,
        "c_suresh": c_suresh, "c_aditya": c_aditya, "c_rahul": c_rahul, "c_ramesh": c_ramesh,
        "c_store2": c_store2
    }


# ═════════════════════════════════════════════════════════════════════════════
# 1. WRITE-ACTION & CART MUTATION TESTS (Bug One)
# ═════════════════════════════════════════════════════════════════════════════

def test_remove_existing_item_changes_draft_bill(seed_environment):
    env = seed_environment
    s1 = env["s1"]

    draft = ChatCartEngine.add_item_to_bill(
        store_id=s1.store_id,
        items=[{"name": "Fortune Oil", "quantity": 2.0}, {"name": "Sugar", "quantity": 1.0}],
        turn_id="t1"
    )
    draft_id = draft["draft_bill_id"]
    assert draft["total"] == 324.0  # (2*140) + (1*44)

    # Remove Sugar
    res = ChatCartEngine.remove_cart_item(
        store_id=s1.store_id,
        draft_bill_id=draft_id,
        target="Sugar",
        turn_id="t2"
    )

    assert res["status"] == "success"
    assert res["success"] is True
    assert res["new_total"] == 280.0
    assert len(res["line_items"]) == 1
    assert res["line_items"][0]["name"] == "Fortune Oil 1L"
    assert "hata diya" in res["reply"]
    assert "280" in res["reply"]

    # Verify authoritative database state
    db_draft = DraftBill.query.filter_by(draft_bill_id=draft_id).first()
    assert float(db_draft.total) == 280.0
    items_in_db = json.loads(db_draft.line_items_json)
    assert len(items_in_db) == 1
    assert items_in_db[0]["name"] == "Fortune Oil 1L"

def test_remove_missing_item_does_not_claim_success(seed_environment):
    env = seed_environment
    s1 = env["s1"]

    draft = ChatCartEngine.add_item_to_bill(
        store_id=s1.store_id,
        items=[{"name": "Fortune Oil", "quantity": 1.0}],
        turn_id="t1"
    )
    draft_id = draft["draft_bill_id"]

    # Attempt to remove "Maggi" which is not in the cart
    res = ChatCartEngine.remove_cart_item(
        store_id=s1.store_id,
        draft_bill_id=draft_id,
        target="Maggi",
        turn_id="t2"
    )

    assert res["status"] == "not_found"
    assert res["success"] is False
    assert res["error_code"] == "ITEM_NOT_FOUND"
    assert "Is bill mein 'Maggi' nahi hai." in res["reply"]

    # Verify cart was NOT mutated
    db_draft = DraftBill.query.filter_by(draft_bill_id=draft_id).first()
    assert float(db_draft.total) == 140.0
    assert len(json.loads(db_draft.line_items_json)) == 1

def test_remove_from_empty_cart_reports_empty(seed_environment):
    env = seed_environment
    s1 = env["s1"]

    # Create empty draft
    draft = DraftBill(
        draft_bill_id="empty_draft_01",
        store_id=s1.store_id,
        line_items_json="[]",
        subtotal=Decimal('0.00'),
        total=Decimal('0.00')
    )
    db.session.add(draft)
    db.session.commit()

    res = ChatCartEngine.remove_cart_item(
        store_id=s1.store_id,
        draft_bill_id="empty_draft_01",
        target="Maggi"
    )

    assert res["status"] == "cart_empty"
    assert res["success"] is False
    assert "Cart pehle se khali hai." in res["reply"]

def test_ambiguous_matches_trigger_clarification(seed_environment):
    env = seed_environment
    s1 = env["s1"]

    # Add both "Maggi Masala" and "Maggi Atta"
    draft = ChatCartEngine.add_item_to_bill(
        store_id=s1.store_id,
        items=[{"name": "Maggi Masala Noodles 70g", "quantity": 2.0}, {"name": "Maggi Atta Noodles 72g", "quantity": 1.0}],
        turn_id="t1"
    )
    draft_id = draft["draft_bill_id"]

    # User says "Maggi hata do" -> ambiguous target
    res = ChatCartEngine.remove_cart_item(
        store_id=s1.store_id,
        draft_bill_id=draft_id,
        target="Maggi",
        turn_id="t2"
    )

    assert res["status"] == "needs_clarification"
    assert res["success"] is False
    assert res["error_code"] == "AMBIGUOUS_ITEM"
    assert "Kaunsi Maggi hatani hai?" in res["reply"]

    # Verify NEITHER was deleted
    db_draft = DraftBill.query.filter_by(draft_bill_id=draft_id).first()
    items = json.loads(db_draft.line_items_json)
    assert len(items) == 2

def test_remove_specified_quantity(seed_environment):
    env = seed_environment
    s1 = env["s1"]

    draft = ChatCartEngine.add_item_to_bill(
        store_id=s1.store_id,
        items=[{"name": "Fortune Oil", "quantity": 4.0}],
        turn_id="t1"
    )
    draft_id = draft["draft_bill_id"]

    # Remove 1 oil
    res = ChatCartEngine.remove_cart_item(
        store_id=s1.store_id,
        draft_bill_id=draft_id,
        target="Fortune Oil",
        quantity=1.0,
        turn_id="t2"
    )

    assert res["status"] == "success"
    assert res["quantity_removed"] == 1.0
    assert res["fully_removed"] is False
    assert res["new_total"] == 420.0  # 3 * 140

    db_draft = DraftBill.query.filter_by(draft_bill_id=draft_id).first()
    items = json.loads(db_draft.line_items_json)
    assert items[0]["quantity"] == 3.0

def test_undo_restores_prior_cart_state(seed_environment):
    env = seed_environment
    s1 = env["s1"]

    draft = ChatCartEngine.add_item_to_bill(
        store_id=s1.store_id,
        items=[{"name": "Sugar", "quantity": 2.0}],
        turn_id="turn_add"
    )
    draft_id = draft["draft_bill_id"]
    assert draft["total"] == 88.0

    # Remove Sugar
    ChatCartEngine.remove_cart_item(
        store_id=s1.store_id,
        draft_bill_id=draft_id,
        target="Sugar",
        turn_id="turn_rem"
    )
    draft_after_rem = DraftBill.query.filter_by(draft_bill_id=draft_id).first()
    assert float(draft_after_rem.total) == 0.0

    # Undo
    undo_res = ChatCartEngine.undo_last_cart_edit(store_id=s1.store_id, draft_bill_id=draft_id)
    assert undo_res["status"] == "success"
    assert undo_res["success"] is True

    draft_restored = DraftBill.query.filter_by(draft_bill_id=draft_id).first()
    assert float(draft_restored.total) == 88.0
    items = json.loads(draft_restored.line_items_json)
    assert len(items) == 1
    assert items[0]["name"] == "Sugar M-30"

def test_multi_action_turn_never_claims_false_success(seed_environment):
    env = seed_environment
    s1 = env["s1"]

    # Active draft with Fortune Oil
    draft = ChatCartEngine.add_item_to_bill(
        store_id=s1.store_id,
        items=[{"name": "Fortune Oil", "quantity": 1.0}],
        turn_id="t1"
    )

    session = ChatSession(
        session_id="test_sess_01",
        store_id=s1.store_id,
        user_id=env["u1_owner"].user_id,
        language="hi",
        state="idle",
        active_draft_bill_id=draft["draft_bill_id"]
    )
    db.session.add(session)
    db.session.commit()

    # User says "Bill se Maggi hata do" -> tool_remove_cart_item for Maggi
    actions = [{"tool": "tool_remove_cart_item", "params": {"target": "Maggi"}}]
    payload, status_code = process_multi_action_turn(
        action_items=actions,
        session=session,
        user_role="owner",
        raw_text="Bill se Maggi hata do"
    )

    assert status_code == 200
    assert payload["status"] == "not_found"
    assert "Is bill mein 'Maggi' nahi hai." in payload["reply"]
    # CRITICAL: Must NEVER say "Kaam ho gaya."
    assert "Kaam ho gaya." not in payload["reply"]


# ═════════════════════════════════════════════════════════════════════════════
# 2. UDHAAR QUERY TESTS (Bug Two)
# ═════════════════════════════════════════════════════════════════════════════

def test_highest_udhaar_returns_correct_single_winner(seed_environment):
    """
    Suresh: ₹2,400
    Aditya: ₹1,056
    Rahul: ₹376
    Winner must be Suresh.
    """
    env = seed_environment
    s1 = env["s1"]

    res = ToolRouter.tool_list_udhaar_customers(
        store_id=s1.store_id,
        user_role="owner",
        operation="max",
        limit=1
    )

    assert res["success"] is True
    assert res["operation"] == "max"
    assert res["max_balance"] == 2400.0
    assert len(res["winners"]) == 1
    assert res["winners"][0]["name"] == "Suresh"
    assert "Suresh ka sabse zyada udhaar hai — ₹2,400." in res["reply"]

def test_tied_maximum_balances_handled_correctly(seed_environment):
    """
    If another customer matches the maximum balance, both must be reported.
    """
    env = seed_environment
    s1 = env["s1"]

    # Give Ramesh additional credit so his balance becomes exactly 2400 (tied with Suresh)
    c_ramesh = env["c_ramesh"]
    KhataEngine.add_credit_entry(c_ramesh.customer_id, s1.store_id, env["u1_owner"].user_id, Decimal('2400.00'))
    db.session.commit()

    res = ToolRouter.tool_list_udhaar_customers(
        store_id=s1.store_id,
        user_role="owner",
        operation="max",
        limit=1
    )

    assert res["success"] is True
    assert res["max_balance"] == 2400.0
    assert len(res["winners"]) == 2
    winner_names = {w["name"] for w in res["winners"]}
    assert winner_names == {"Suresh", "Ramesh"}
    assert "sabka barabar sabse zyada udhaar hai" in res["reply"]

def test_top_n_queries_return_correct_count(seed_environment):
    env = seed_environment
    s1 = env["s1"]

    res = ToolRouter.tool_list_udhaar_customers(
        store_id=s1.store_id,
        user_role="owner",
        operation="top",
        limit=2
    )

    assert res["success"] is True
    assert "Top 2 udhaar wale customers" in res["reply"]
    # Suresh (2400) and Aditya (1056)
    assert "Suresh" in res["reply"]
    assert "Aditya" in res["reply"]
    assert "Rahul" not in res["reply"]

def test_threshold_queries_filter_correctly(seed_environment):
    env = seed_environment
    s1 = env["s1"]

    # Threshold > 1000: Suresh (2400) and Aditya (1056) qualify, Rahul (376) does not
    res = ToolRouter.tool_list_udhaar_customers(
        store_id=s1.store_id,
        user_role="owner",
        operation="threshold",
        min_balance=1000.0
    )

    assert res["success"] is True
    assert "₹1,000 se zyada udhaar wale 2 customers" in res["reply"]
    assert "Suresh" in res["reply"]
    assert "Aditya" in res["reply"]
    assert "Rahul" not in res["reply"]

def test_all_customers_query_returns_complete_list(seed_environment):
    env = seed_environment
    s1 = env["s1"]

    res = ToolRouter.tool_list_udhaar_customers(
        store_id=s1.store_id,
        user_role="owner",
        operation="list"
    )

    assert res["success"] is True
    assert res["total_customers"] == 3  # Suresh, Aditya, Rahul (Ramesh has 0)
    assert res["total_receivable"] == 2400.0 + 1056.0 + 376.0  # 3832.0
    assert "Kul 3 customers" in res["reply"]

def test_multi_store_isolation_enforced(seed_environment):
    env = seed_environment
    s1 = env["s1"]
    s2 = env["s2"]

    # Store 1 query
    res1 = ToolRouter.tool_list_udhaar_customers(store_id=s1.store_id, user_role="owner", operation="max")
    # Store 2 customer must NOT appear in Store 1
    assert "Store2 Customer" not in res1["reply"]
    assert res1["max_balance"] == 2400.0

    # Store 2 query
    res2 = ToolRouter.tool_list_udhaar_customers(store_id=s2.store_id, user_role="owner", operation="max")
    assert res2["winners"][0]["name"] == "Store2 Customer"
    assert res2["max_balance"] == 10000.0

def test_payments_reduce_outstanding_balance_correctly(seed_environment):
    env = seed_environment
    s1 = env["s1"]
    c_suresh = env["c_suresh"]

    # Record 2000 payment for Suresh
    KhataEngine.add_payment_entry(c_suresh.customer_id, s1.store_id, env["u1_owner"].user_id, Decimal('2000.00'))
    db.session.commit()

    # Now Suresh's balance is 400. Aditya (1056) should become the new max!
    res = ToolRouter.tool_list_udhaar_customers(store_id=s1.store_id, user_role="owner", operation="max")
    assert res["winners"][0]["name"] == "Aditya"
    assert res["max_balance"] == 1056.0

def test_empty_dataset_handling(seed_environment):
    env = seed_environment
    s = Store(name="Empty Store")
    db.session.add(s)
    db.session.commit()

    res = ToolRouter.tool_list_udhaar_customers(store_id=s.store_id, user_role="owner", operation="max")
    assert res["success"] is True
    assert "Koi bhi customer ka udhaar baki nahi hai." in res["reply"]


# ═════════════════════════════════════════════════════════════════════════════
# 3. FAST MATCHER SEMANTIC INTENT MAPPING TESTS
# ═════════════════════════════════════════════════════════════════════════════

def test_fast_matcher_item_removal():
    # Hindi "Bill se Maggi hata do"
    acts, _ = match_local_fast_intent("Bill se Maggi hata do")
    assert acts == [{"tool": "tool_remove_cart_item", "params": {"target": "maggi"}}]

    # "maggi hata do"
    acts, _ = match_local_fast_intent("maggi hata do")
    assert acts == [{"tool": "tool_remove_cart_item", "params": {"target": "maggi"}}]

    # Quantity "2 maggi hata do"
    acts, _ = match_local_fast_intent("2 maggi hata do")
    assert acts == [{"tool": "tool_remove_cart_item", "params": {"target": "maggi", "quantity": 2.0}}]

    # English "remove sugar from bill"
    acts, _ = match_local_fast_intent("remove sugar from bill")
    assert acts == [{"tool": "tool_remove_cart_item", "params": {"target": "sugar"}}]

    # "last item hatao"
    acts, _ = match_local_fast_intent("pichla item hatao")
    assert acts == [{"tool": "tool_remove_last_item", "params": {}}]

def test_fast_matcher_udhaar_variations():
    # Max udhaar query
    acts, _ = match_local_fast_intent("Sabse zyada udhaar kiska hai?")
    assert acts == [{"tool": "tool_list_udhaar_customers", "params": {"operation": "max", "limit": 1}}]

    acts, _ = match_local_fast_intent("Who has the most udhaar?")
    assert acts == [{"tool": "tool_list_udhaar_customers", "params": {"operation": "max", "limit": 1}}]

    acts, _ = match_local_fast_intent("kiska sabse zyada udhaar hai")
    assert acts == [{"tool": "tool_list_udhaar_customers", "params": {"operation": "max", "limit": 1}}]

    # Top N query
    acts, _ = match_local_fast_intent("Top 5 udhaar wale customers")
    assert acts == [{"tool": "tool_list_udhaar_customers", "params": {"operation": "top", "limit": 5}}]

    # Threshold query
    acts, _ = match_local_fast_intent("1000 se zyada udhaar")
    assert acts == [{"tool": "tool_list_udhaar_customers", "params": {"operation": "threshold", "min_balance": 1000.0}}]

    # General list
    acts, _ = match_local_fast_intent("customer udhaar")
    assert acts == [{"tool": "tool_list_udhaar_customers", "params": {}}]
