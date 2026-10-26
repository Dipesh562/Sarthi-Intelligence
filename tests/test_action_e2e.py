import pytest
import json
from decimal import Decimal
from datetime import datetime, timezone
from app import create_app
from app.extensions import db
from app.models import (
    Store, User, Product, Inventory, Customer,
    DraftBill, ChatSession, ChatActionLog, Transaction,
    DraftBillUndoLog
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
def client(app):
    return app.test_client()

@pytest.fixture
def seed_data(client):
    # Register Owner
    client.post('/api/v1/auth/register_owner', json={
        "store_name": "Karvenagar Kirana",
        "name": "Ramesh Owner",
        "phone": "9876543210",
        "password": "password123"
    })
    client.post('/api/v1/auth/login', json={"phone": "9876543210", "password": "password123"})

    owner = User.query.filter_by(phone="9876543210").first()
    store = db.session.get(Store, owner.store_id)

    # Register Helper in the same store
    helper = User(
        name="Suresh Helper",
        phone="9876543211",
        password_hash=owner.password_hash,
        role="helper",
        store_id=store.store_id
    )
    db.session.add(helper)
    db.session.flush()

    # Products & Inventory
    p1 = Product(
        store_id=store.store_id,
        name="Surf Excel 500g",
        normalized_name="surf excel 500g",
        unit="packet",
        price=Decimal('60.00'),
        cost_price=Decimal('50.00')
    )
    p2 = Product(
        store_id=store.store_id,
        name="Sugar M-30",
        normalized_name="sugar m 30",
        unit="kg",
        price=Decimal('44.00'),
        cost_price=Decimal('40.00')
    )
    db.session.add_all([p1, p2])
    db.session.flush()

    inv1 = Inventory(product_id=p1.product_id, quantity_on_hand=Decimal('20.0'))
    inv2 = Inventory(product_id=p2.product_id, quantity_on_hand=Decimal('50.0'))
    db.session.add_all([inv1, inv2])

    # Customer
    c1 = Customer(
        store_id=store.store_id,
        name="Anil Sharma",
        phone="9988776655"
    )
    db.session.add(c1)
    db.session.flush()

    from app.services.khata_engine import KhataEngine
    KhataEngine.add_credit_entry(
        customer_id=c1.customer_id,
        store_id=store.store_id,
        user_id=owner.user_id,
        amount=Decimal('1500.00')
    )

    # Chat Session for Owner
    sess = ChatSession(
        session_id="sess_e2e_owner",
        store_id=store.store_id,
        user_id=owner.user_id,
        language="hi",
        state="idle"
    )
    db.session.add(sess)
    db.session.commit()

    return {
        "store": store,
        "owner": owner,
        "helper": helper,
        "p1": p1,
        "p2": p2,
        "c1": c1,
        "session": sess
    }


def test_scenario_a_voice_wake_cart_and_confirm_bill(client, seed_data):
    """
    Scenario A: Voice wake utterance adds item to cart -> confirm cash bill -> verify DB updates.
    """
    store = seed_data["store"]
    p1 = seed_data["p1"]
    sess_id = seed_data["session"].session_id

    # 1. Turn 1: Add item to cart via tool_add_item_to_bill
    cart_turn_res = client.post('/api/v1/chat/turn', json={
        "session_id": sess_id,
        "text": "hey chotu 2 packet surf excel daalo",
        "source": "voice",
        "actions": [{
            "tool": "tool_add_item_to_bill",
            "params": {"items": [{"product_name": "Surf Excel 500g", "quantity": 2.0}]}
        }]
    })
    assert cart_turn_res.status_code == 200
    cart_data = cart_turn_res.get_json()
    assert cart_data["status"] == "success"

    # Verify DraftBill exists
    draft = DraftBill.query.filter_by(store_id=store.store_id).first()
    assert draft is not None
    items = json.loads(draft.line_items_json)
    assert len(items) == 1
    assert items[0]["product_id"] == p1.product_id
    assert items[0]["quantity"] == 2.0

    # 2. Turn 2: Propose bill confirmation
    propose_res = client.post('/api/v1/chat/turn', json={
        "session_id": sess_id,
        "text": "hey chotu bill bana do",
        "source": "voice",
        "draft_bill_id": draft.draft_bill_id,
        "actions": [{
            "tool": "tool_confirm_bill",
            "params": {"draft_bill_id": draft.draft_bill_id, "payment_status": "cash"}
        }]
    })
    assert propose_res.status_code == 200
    prop_data = propose_res.get_json()
    assert prop_data["status"] == "awaiting_confirm"
    pending_id = prop_data["pending_id"]

    # 3. Turn 3: Confirm bill via voice ("hey chotu haan")
    confirm_res = client.post('/api/v1/chat/turn', json={
        "session_id": sess_id,
        "text": "hey chotu haan",
        "source": "voice"
    })
    assert confirm_res.status_code == 200
    conf_data = confirm_res.get_json()
    assert conf_data["status"] == "success"

    # Verify DraftBill was deleted (committed bill deletes draft)
    reloaded_draft = db.session.get(DraftBill, draft.draft_bill_id)
    assert reloaded_draft is None

    # Verify inventory was decremented from 20.0 to 18.0
    inv = Inventory.query.filter_by(product_id=p1.product_id).first()
    assert float(inv.quantity_on_hand) == 18.0

    # Verify Transaction table
    txn = Transaction.query.filter_by(store_id=store.store_id).order_by(Transaction.created_at.desc()).first()
    assert txn is not None
    assert float(txn.total) == 120.0  # 2 * 60.0
    assert txn.payment_status == "paid"


def test_scenario_b_stock_update_card_button_confirm(client, seed_data):
    """
    Scenario B: Stock update -> propose card -> button click confirm -> verify audit log.
    """
    p2 = seed_data["p2"]
    sess_id = seed_data["session"].session_id

    # 1. Propose stock update (High Risk)
    prop_res = client.post('/api/v1/chat/turn', json={
        "session_id": sess_id,
        "text": "sugar ka stock 60 kar do",
        "source": "text",
        "actions": [{
            "tool": "tool_manage_stock",
            "params": {"product_name": "Sugar M-30", "value": 60.0, "mode": "set"}
        }]
    })
    assert prop_res.status_code == 200
    prop_data = prop_res.get_json()
    assert prop_data["status"] == "awaiting_confirm"
    assert prop_data["is_high_risk"] is True
    pending_id = prop_data["pending_id"]

    # 2. Button click confirm via /api/v1/chat/confirm
    confirm_res = client.post('/api/v1/chat/confirm', json={
        "session_id": sess_id,
        "pending_id": pending_id,
        "source": "button"
    })
    assert confirm_res.status_code == 200
    assert confirm_res.get_json()["status"] == "success"

    # Verify inventory updated
    inv = Inventory.query.filter_by(product_id=p2.product_id).first()
    assert float(inv.quantity_on_hand) == 60.0

    # Verify ChatActionLog row has status='success'
    log_entry = ChatActionLog.query.filter_by(
        action_key=f"{pending_id}:0:tool_manage_stock"
    ).first()
    assert log_entry is not None
    assert log_entry.status == 'success'

    # Re-confirming same pending_id returns 409
    dup_res = client.post('/api/v1/chat/confirm', json={
        "session_id": sess_id,
        "pending_id": pending_id,
        "source": "button"
    })
    assert dup_res.status_code == 409
    assert dup_res.get_json()["error"] == "PENDING_ID_MISMATCH"


def test_scenario_c_pronoun_resolution_and_khata_payment(client, seed_data):
    """
    Scenario C: 'Anil Sharma ka khata batao' -> 'uske khate me 500 jama karo' -> confirm.
    """
    c1 = seed_data["c1"]
    sess_id = seed_data["session"].session_id

    # 1. Turn 1: Query customer khata
    q_res = client.post('/api/v1/chat/turn', json={
        "session_id": sess_id,
        "text": "Anil Sharma ka khata batao",
        "source": "text",
        "actions": [{
            "tool": "tool_khata_balance",
            "params": {"customer_name": "Anil Sharma"}
        }]
    })
    assert q_res.status_code == 200
    q_data = q_res.get_json()
    assert q_data["status"] == "success"

    # Verify session has tracked last_referenced_customer_id
    reloaded_sess = db.session.get(ChatSession, sess_id)
    assert reloaded_sess.last_referenced_customer_id == c1.customer_id

    # 2. Turn 2: Speak in pronoun "uske khate me 500 jama karo" (customer_ref="last")
    pronoun_res = client.post('/api/v1/chat/turn', json={
        "session_id": sess_id,
        "text": "uske khate me 500 jama karo",
        "source": "text",
        "actions": [{
            "tool": "tool_manage_khata",
            "params": {"customer_ref": "last", "amount": 500.0, "type": "payment"}
        }]
    })
    assert pronoun_res.status_code == 200
    p_data = pronoun_res.get_json()
    assert p_data["status"] == "awaiting_confirm"
    pending_id = p_data["pending_id"]

    # 3. Confirm payment with typed "theek hai"
    conf_res = client.post('/api/v1/chat/turn', json={
        "session_id": sess_id,
        "text": "theek hai",
        "source": "text"
    })
    assert conf_res.status_code == 200

    # Verify customer balance decremented by 500 (1500 -> 1000)
    from app.services.khata_engine import KhataEngine
    new_bal = KhataEngine.get_customer_balance(c1.customer_id)
    assert float(new_bal) == 1000.0


def test_scenario_d_clear_cart_and_undo_recovery(client, seed_data):
    """
    Scenario D: Add items to cart -> clear cart -> undo -> verify complete cart recovery.
    """
    store = seed_data["store"]
    p1 = seed_data["p1"]
    p2 = seed_data["p2"]
    sess_id = seed_data["session"].session_id

    # 1. Add two items to cart
    add_res = client.post('/api/v1/chat/turn', json={
        "session_id": sess_id,
        "text": "add surf excel and sugar",
        "source": "text",
        "actions": [
            {"tool": "tool_add_item_to_bill", "params": {"items": [{"product_name": "Surf Excel 500g", "quantity": 1.0}]}},
            {"tool": "tool_add_item_to_bill", "params": {"items": [{"product_name": "Sugar M-30", "quantity": 2.0}]}}
        ]
    })
    assert add_res.status_code == 200

    draft = DraftBill.query.filter_by(store_id=store.store_id).first()
    assert draft is not None
    init_items = json.loads(draft.line_items_json)
    assert len(init_items) == 2

    # 2. Propose clear cart
    clear_prop_res = client.post('/api/v1/chat/turn', json={
        "session_id": sess_id,
        "text": "clear cart",
        "source": "text",
        "draft_bill_id": draft.draft_bill_id,
        "actions": [{"tool": "tool_clear_cart", "params": {"draft_bill_id": draft.draft_bill_id}}]
    })
    assert clear_prop_res.status_code == 200
    assert clear_prop_res.get_json()["status"] == "awaiting_confirm"
    pending_id = clear_prop_res.get_json()["pending_id"]

    # 3. Confirm clear cart
    clear_conf_res = client.post('/api/v1/chat/confirm', json={
        "session_id": sess_id,
        "pending_id": pending_id,
        "source": "button"
    })
    assert clear_conf_res.status_code == 200

    # Draft bill still exists, but line_items_json is empty []
    reloaded_draft = db.session.get(DraftBill, draft.draft_bill_id)
    assert json.loads(reloaded_draft.line_items_json) == []

    # 4. Request undo: "undo last action"
    undo_res = client.post('/api/v1/chat/turn', json={
        "session_id": sess_id,
        "text": "undo",
        "source": "text",
        "draft_bill_id": draft.draft_bill_id,
        "actions": [{"tool": "tool_undo_last_cart_edit", "params": {"draft_bill_id": draft.draft_bill_id}}]
    })
    assert undo_res.status_code == 200

    # Verify cart recovered to original 2 items!
    final_draft = db.session.get(DraftBill, draft.draft_bill_id)
    final_items = json.loads(final_draft.line_items_json)
    assert len(final_items) == 2
    assert final_items[0]["product_id"] == p1.product_id
    assert final_items[1]["product_id"] == p2.product_id


def test_scenario_e_helper_role_and_balance_masking(client, seed_data):
    """
    Scenario E: Helper role restriction checks (financial reads forbidden, balance masked).
    """
    store = seed_data["store"]
    helper = seed_data["helper"]

    # Login as Helper
    client.post('/api/v1/auth/login', json={"phone": "9876543211", "password": "password123"})

    helper_sess = ChatSession(
        session_id="sess_helper_e2e",
        store_id=store.store_id,
        user_id=helper.user_id,
        language="hi",
        state="idle"
    )
    db.session.add(helper_sess)
    db.session.commit()

    # 1. Helper attempts financial sales query -> 403 Forbidden
    sales_res = client.post('/api/v1/chat/turn', json={
        "session_id": "sess_helper_e2e",
        "text": "aaj ki sale kitni hai",
        "source": "text",
        "actions": [{"tool": "tool_sales_query", "params": {"date_range": "today"}}]
    })
    assert sales_res.status_code == 403
    assert sales_res.get_json()["error"] == "ROLE_FORBIDDEN"

    # 2. Helper queries customer khata -> 403 Forbidden (financial query is owner-only)
    khata_res = client.post('/api/v1/chat/turn', json={
        "session_id": "sess_helper_e2e",
        "text": "Anil Sharma ka balance batao",
        "source": "text",
        "actions": [{"tool": "tool_khata_balance", "params": {"customer_name": "Anil Sharma"}}]
    })
    assert khata_res.status_code == 403
    assert khata_res.get_json()["error"] == "ROLE_FORBIDDEN"

    # Operational stock query is allowed for helper
    stock_res = client.post('/api/v1/chat/turn', json={
        "session_id": "sess_helper_e2e",
        "text": "sugar ka stock batao",
        "source": "text",
        "actions": [{"tool": "tool_stock_query", "params": {"product_name": "Sugar M-30"}}]
    })
    assert stock_res.status_code == 200
    assert stock_res.get_json()["status"] == "success"

    # 3. Helper attempts manual debt credit -> 403 Forbidden
    credit_res = client.post('/api/v1/chat/turn', json={
        "session_id": "sess_helper_e2e",
        "text": "Anil ke khate me 500 udhaar likho",
        "source": "text",
        "actions": [{"tool": "tool_manage_khata", "params": {"customer_name": "Anil Sharma", "amount": 500.0, "type": "credit"}}]
    })
    assert credit_res.status_code == 403
    assert credit_res.get_json()["error"] == "ROLE_FORBIDDEN"

    # 4. Helper attempts khata payment collection -> ALLOWED!
    pay_res = client.post('/api/v1/chat/turn', json={
        "session_id": "sess_helper_e2e",
        "text": "Anil se 500 jama mila",
        "source": "text",
        "actions": [{"tool": "tool_manage_khata", "params": {"customer_name": "Anil Sharma", "amount": 500.0, "type": "payment"}}]
    })
    assert pay_res.status_code == 200
    assert pay_res.get_json()["status"] == "awaiting_confirm"
