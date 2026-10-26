import pytest
from decimal import Decimal
import json
from datetime import datetime, timezone
from app import create_app
from app.extensions import db
from app.models import (
    Store, User, Product, Inventory, Customer, Transaction,
    DraftBill, ChatSession, PriceChangeLog, InventoryAdjustment
)
from app.services.chat_tools import ToolRouter
from app.services.chat_write_tools import ChatWriteTools
from app.services.chat_cart_engine import ChatCartEngine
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
def seed_store(app):
    store = Store(name="Kisan Kirana", language_pref="hi-en")
    db.session.add(store)
    db.session.flush()

    owner = User(name="Ramesh Owner", phone="9888888888", password_hash="h", role="owner", store_id=store.store_id)
    helper = User(name="Suresh Helper", phone="9777777777", password_hash="h", role="helper", store_id=store.store_id)
    db.session.add_all([owner, helper])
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
        session_id="sess_test_1",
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
        "helper": helper,
        "p1": p1,
        "p2": p2,
        "c1": c1,
        "session": session
    }

def test_tool_manage_stock_modes_and_owner_only(seed_store):
    store_id = seed_store["store"].store_id
    owner_id = seed_store["owner"].user_id
    p1 = seed_store["p1"]

    # 1. Helper forbidden
    with pytest.raises(RoleForbiddenError):
        ToolRouter.execute(
            "tool_manage_stock",
            {"product_name": p1.name, "mode": "set", "value": 40},
            store_id=store_id, user_id=seed_store["helper"].user_id, user_role="helper"
        )

    # 2. Owner set mode
    res_set = ToolRouter.execute(
        "tool_manage_stock",
        {"product_name": p1.name, "mode": "set", "value": 35.0},
        store_id=store_id, user_id=owner_id, user_role="owner"
    )
    assert res_set["new_stock"] == 35.0

    # 3. Owner add mode
    res_add = ToolRouter.execute(
        "tool_manage_stock",
        {"product_name": p1.name, "mode": "add", "value": 10.0},
        store_id=store_id, user_id=owner_id, user_role="owner"
    )
    assert res_add["new_stock"] == 45.0

    # 4. Owner subtract mode
    res_sub = ToolRouter.execute(
        "tool_manage_stock",
        {"product_name": p1.name, "mode": "subtract", "value": 5.0},
        store_id=store_id, user_id=owner_id, user_role="owner"
    )
    assert res_sub["new_stock"] == 40.0

    # Verify InventoryAdjustment row created
    adj = InventoryAdjustment.query.filter_by(product_id=p1.product_id).first()
    assert adj is not None

def test_tool_set_price_and_warning(seed_store):
    store_id = seed_store["store"].store_id
    owner_id = seed_store["owner"].user_id
    p1 = seed_store["p1"]

    # Helper forbidden
    with pytest.raises(RoleForbiddenError):
        ToolRouter.execute(
            "tool_set_price",
            {"product_name": p1.name, "new_price": 70.0},
            store_id=store_id, user_id=seed_store["helper"].user_id, user_role="helper"
        )

    # Change > 50% triggers warning: 60 -> 100 is +66%
    res = ToolRouter.execute(
        "tool_set_price",
        {"product_name": p1.name, "new_price": 100.0},
        store_id=store_id, user_id=owner_id, user_role="owner"
    )
    assert res["success"] is True
    assert res["old_price"] == 60.0
    assert res["new_price"] == 100.0
    assert "50%" in res["warning"]

    # Verify PriceChangeLog persisted
    log = PriceChangeLog.query.filter_by(product_id=p1.product_id).first()
    assert log is not None
    assert float(log.new_price) == 100.0

def test_tool_manage_khata_payment_and_credit(seed_store):
    store_id = seed_store["store"].store_id
    owner_id = seed_store["owner"].user_id
    helper_id = seed_store["helper"].user_id
    c1 = seed_store["c1"]

    # 1. Owner adds credit (udhaar) ₹500
    res_credit = ToolRouter.execute(
        "tool_manage_khata",
        {"customer_name": c1.name, "amount": 500.0, "type": "credit"},
        store_id=store_id, user_id=owner_id, user_role="owner"
    )
    assert res_credit["new_balance"] == 500.0
    assert "paanch sau" in res_credit["amount_words"]

    # 2. Helper records payment ₹200 (allowed for helper)
    res_pay = ToolRouter.execute(
        "tool_manage_khata",
        {"customer_name": c1.name, "amount": 200.0, "type": "payment"},
        store_id=store_id, user_id=helper_id, user_role="helper"
    )
    assert res_pay["success"] is True
    # Balance must be masked for helper
    assert res_pay["new_balance"] is None
    assert res_pay["old_balance"] is None

    # 3. Helper attempting manual credit is blocked
    with pytest.raises(RoleForbiddenError):
        ToolRouter.execute(
            "tool_manage_khata",
            {"customer_name": c1.name, "amount": 100.0, "type": "credit"},
            store_id=store_id, user_id=helper_id, user_role="helper"
        )

    # 4. Overpayment warning check
    res_overpay = ToolRouter.execute(
        "tool_manage_khata",
        {"customer_name": c1.name, "amount": 1000.0, "type": "payment"},
        store_id=store_id, user_id=owner_id, user_role="owner"
    )
    assert res_overpay["overpayment_warning"] is True

def test_tool_confirm_bill_and_udhaar_clarification(seed_store):
    store_id = seed_store["store"].store_id
    owner_id = seed_store["owner"].user_id
    helper_id = seed_store["helper"].user_id

    # Create draft bill
    draft = ChatCartEngine.add_item_to_bill(
        store_id=store_id,
        items=[{"name": "Surf Excel", "quantity": 1.0}],
        turn_id="t1"
    )
    draft_id = draft["draft_bill_id"]

    # Udhaar without customer raises error
    with pytest.raises(ValueError) as exc:
        ToolRouter.execute(
            "tool_confirm_bill",
            {"draft_bill_id": draft_id, "payment_status": "udhaar"},
            store_id=store_id, user_id=owner_id, user_role="owner"
        )
    assert "CUSTOMER_REQUIRED_FOR_UDHAAR" in str(exc.value)

    # Cash confirm by helper succeeds and masks balance
    res_helper = ToolRouter.execute(
        "tool_confirm_bill",
        {"draft_bill_id": draft_id, "payment_status": "cash"},
        store_id=store_id, user_id=helper_id, user_role="helper"
    )
    assert res_helper["payment_status"] == "cash"
    assert res_helper["new_khata_balance"] is None

def test_tool_add_customer_and_duplicate_warning(seed_store):
    store_id = seed_store["store"].store_id
    owner_id = seed_store["owner"].user_id

    # Add existing customer name -> returns duplicate warning
    res_dup = ToolRouter.execute(
        "tool_add_customer",
        {"name": "Anil Sharma", "phone": "9876543210"},
        store_id=store_id, user_id=owner_id, user_role="owner"
    )
    assert res_dup["is_duplicate"] is True
    assert "pehle se maujood" in res_dup["warning"]

    # Add new customer
    res_new = ToolRouter.execute(
        "tool_add_customer",
        {"name": "Vikram Singh", "phone": "9112233445"},
        store_id=store_id, user_id=owner_id, user_role="owner"
    )
    assert res_new["is_duplicate"] is False
    assert res_new["warning"] is None

def test_tool_add_product_owner_only(seed_store):
    store_id = seed_store["store"].store_id
    owner_id = seed_store["owner"].user_id
    helper_id = seed_store["helper"].user_id

    # Helper rejected
    with pytest.raises(RoleForbiddenError):
        ToolRouter.execute(
            "tool_add_product",
            {"name": "Tata Salt 1kg", "price": 28.0, "unit": "packet", "opening_stock": 25.0},
            store_id=store_id, user_id=helper_id, user_role="helper"
        )

    # Owner succeeds
    res = ToolRouter.execute(
        "tool_add_product",
        {"name": "Tata Salt 1kg", "price": 28.0, "unit": "packet", "opening_stock": 25.0},
        store_id=store_id, user_id=owner_id, user_role="owner"
    )
    assert res["success"] is True
    prod = Product.query.filter_by(name="Tata Salt 1kg").first()
    assert prod is not None
    assert float(prod.price) == 28.0
    inv = Inventory.query.filter_by(product_id=prod.product_id).first()
    assert float(inv.quantity_on_hand) == 25.0

def test_propose_action_card_generation(seed_store):
    session = seed_store["session"]
    store_id = seed_store["store"].store_id
    p1 = seed_store["p1"]

    actions = [
        {
            "tool": "tool_manage_stock",
            "params": {"product_name": p1.name, "mode": "set", "value": 50.0}
        }
    ]

    card = ChatWriteTools.propose_action(
        session=session,
        action_items=actions,
        user_role="owner",
        lang="hi"
    )

    assert card["state"] == "awaiting_confirm"
    assert card["pending_id"].startswith("pen_")
    assert "ka stock" in card["reply"]
    assert card["is_high_risk"] is True
    assert session.state == "awaiting_confirm"
    assert session.pending_id == card["pending_id"]
    assert session.pending_expires_at is not None
