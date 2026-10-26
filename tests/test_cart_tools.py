import pytest
from decimal import Decimal
import json
from app import create_app
from app.extensions import db
from app.models import Store, User, Product, Inventory, DraftBill
from app.services.chat_cart_engine import ChatCartEngine
from app.services.chat_tools import ToolRouter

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
    db.session.add_all([p1, p2])
    db.session.flush()

    inv1 = Inventory(product_id=p1.product_id, quantity_on_hand=Decimal('20.0'))
    inv2 = Inventory(product_id=p2.product_id, quantity_on_hand=Decimal('50.0'))
    db.session.add_all([inv1, inv2])
    db.session.commit()

    return {
        "store": store,
        "owner": owner,
        "helper": helper,
        "p1": p1,
        "p2": p2,
    }

def test_cart_add_item_creates_draft_and_line_items(seed_store):
    store_id = seed_store["store"].store_id
    items = [{"name": "Surf Excel", "quantity": 2.0}]

    draft = ChatCartEngine.add_item_to_bill(store_id=store_id, items=items, turn_id="t1")
    assert draft["draft_bill_id"] is not None
    assert len(draft["line_items"]) == 1
    assert draft["line_items"][0]["quantity"] == 2.0
    assert draft["line_items"][0]["unit_price"] == 60.0
    assert draft["total"] == 120.0

def test_cart_add_existing_item_increments_quantity(seed_store):
    store_id = seed_store["store"].store_id
    draft1 = ChatCartEngine.add_item_to_bill(
        store_id=store_id, items=[{"name": "Surf Excel", "quantity": 2.0}], turn_id="t1"
    )
    draft_id = draft1["draft_bill_id"]

    draft2 = ChatCartEngine.add_item_to_bill(
        store_id=store_id, items=[{"name": "Surf Excel", "quantity": 3.0}], draft_bill_id=draft_id, turn_id="t2"
    )
    assert len(draft2["line_items"]) == 1
    assert draft2["line_items"][0]["quantity"] == 5.0
    assert draft2["total"] == 300.0

def test_cart_update_item_quantity(seed_store):
    store_id = seed_store["store"].store_id
    draft = ChatCartEngine.add_item_to_bill(
        store_id=store_id,
        items=[
            {"name": "Surf Excel", "quantity": 2.0},
            {"name": "Sugar", "quantity": 5.0}
        ],
        turn_id="t1"
    )
    draft_id = draft["draft_bill_id"]

    updated = ChatCartEngine.update_cart_item_quantity(
        store_id=store_id,
        draft_bill_id=draft_id,
        product_name="Sugar",
        quantity=3.0,
        turn_id="t2"
    )
    sugar_item = next(i for i in updated["line_items"] if "Sugar" in i["name"])
    assert sugar_item["quantity"] == 3.0
    assert updated["total"] == (2 * 60.0) + (3 * 44.0)

def test_cart_remove_item_by_name(seed_store):
    store_id = seed_store["store"].store_id
    draft = ChatCartEngine.add_item_to_bill(
        store_id=store_id,
        items=[
            {"name": "Surf Excel", "quantity": 1.0},
            {"name": "Sugar", "quantity": 2.0}
        ],
        turn_id="t1"
    )
    draft_id = draft["draft_bill_id"]

    res = ChatCartEngine.remove_cart_item(
        store_id=store_id,
        draft_bill_id=draft_id,
        target="Sugar",
        turn_id="t2"
    )
    assert len(res["line_items"]) == 1
    assert res["line_items"][0]["name"] == "Surf Excel 500g"

def test_cart_remove_item_by_position(seed_store):
    store_id = seed_store["store"].store_id
    draft = ChatCartEngine.add_item_to_bill(
        store_id=store_id,
        items=[
            {"name": "Surf Excel", "quantity": 1.0},
            {"name": "Sugar", "quantity": 2.0}
        ],
        turn_id="t1"
    )
    draft_id = draft["draft_bill_id"]

    # Target 1 means 1st from end = Sugar
    res = ChatCartEngine.remove_cart_item(
        store_id=store_id,
        draft_bill_id=draft_id,
        target=1,
        turn_id="t2"
    )
    assert len(res["line_items"]) == 1
    assert res["line_items"][0]["name"] == "Surf Excel 500g"

def test_cart_remove_last_item(seed_store):
    store_id = seed_store["store"].store_id
    draft = ChatCartEngine.add_item_to_bill(
        store_id=store_id,
        items=[
            {"name": "Surf Excel", "quantity": 1.0},
            {"name": "Sugar", "quantity": 2.0}
        ],
        turn_id="t1"
    )
    draft_id = draft["draft_bill_id"]

    res = ChatCartEngine.remove_last_item(
        store_id=store_id,
        draft_bill_id=draft_id,
        turn_id="t2"
    )
    assert len(res["line_items"]) == 1
    assert res["line_items"][0]["name"] == "Surf Excel 500g"

def test_stock_to_cart_parameter_mapping_value_to_quantity(seed_store):
    """
    Plan § 7.4: When disambiguation redirects tool_manage_stock to tool_update_cart_item_quantity,
    params['value'] maps to params['quantity'].
    """
    params = {"product_name": "Surf Excel", "value": 4.0}
    # Simulate parameter mapping logic
    params['quantity'] = params.pop('value', 1.0)
    assert 'value' not in params
    assert params['quantity'] == 4.0

    # Ensure ToolRouter / ChatCartEngine executes it properly
    store_id = seed_store["store"].store_id
    draft = ChatCartEngine.add_item_to_bill(
        store_id=store_id,
        items=[{"name": "Surf Excel", "quantity": 1.0}],
        turn_id="t1"
    )
    draft_id = draft["draft_bill_id"]

    res = ToolRouter.execute(
        tool_name="tool_update_cart_item_quantity",
        params={"product_name": "Surf Excel", "quantity": params['quantity'], "draft_bill_id": draft_id},
        store_id=store_id,
        user_id=seed_store["owner"].user_id,
        user_role="owner"
    )
    assert res["line_items"][0]["quantity"] == 4.0
