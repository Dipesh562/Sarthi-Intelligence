import pytest
from datetime import datetime, timezone, timedelta
from decimal import Decimal
import json
from app import create_app
from app.extensions import db
from app.models import (
    Store, User, Product, Inventory, Customer, Transaction, TransactionItem,
    KhataEntry, DraftBill
)
from app.services.chat_tools import ToolRouter
from app.services.date_resolver import resolve_date_range
from app.services.chat_formatters import amount_to_words, validate_and_format_amount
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
def seed_store_data(app):
    store = Store(name="Kisan Kirana", language_pref="hi-en")
    db.session.add(store)
    db.session.flush()

    owner = User(name="Ramesh Owner", phone="9888888888", password_hash="h", role="owner", store_id=store.store_id)
    helper = User(name="Suresh Helper", phone="9777777777", password_hash="h", role="helper", store_id=store.store_id)
    db.session.add_all([owner, helper])
    db.session.flush()

    # Product 1: Surf Excel (has cost_price)
    p1 = Product(
        store_id=store.store_id, name="Surf Excel 500g", normalized_name="surf excel 500g",
        unit="packet", price=Decimal('60.00'), cost_price=Decimal('50.00')
    )
    db.session.add(p1)
    db.session.flush()
    inv1 = Inventory(product_id=p1.product_id, quantity_on_hand=Decimal('15.0'))
    db.session.add(inv1)

    # Product 2: Sugar (has cost_price, low stock <= 5)
    p2 = Product(
        store_id=store.store_id, name="Sugar M-30", normalized_name="sugar m 30",
        unit="kg", price=Decimal('46.00'), cost_price=Decimal('40.00')
    )
    db.session.add(p2)
    db.session.flush()
    inv2 = Inventory(product_id=p2.product_id, quantity_on_hand=Decimal('3.0'))
    db.session.add(inv2)

    # Product 3: Loose Atta (cost_price is NULL to test profit exclusion)
    p3 = Product(
        store_id=store.store_id, name="Loose Wheat Atta", normalized_name="loose wheat atta",
        unit="kg", price=Decimal('35.00'), cost_price=None
    )
    db.session.add(p3)
    db.session.flush()
    inv3 = Inventory(product_id=p3.product_id, quantity_on_hand=Decimal('2.0'))
    db.session.add(inv3)

    # Customer 1: Anil Patil (owes 300)
    c1 = Customer(store_id=store.store_id, name="Anil Patil", phone="9111111111")
    db.session.add(c1)
    db.session.flush()
    k1 = KhataEntry(customer_id=c1.customer_id, store_id=store.store_id, recorded_by_user_id=owner.user_id, type='credit', amount=Decimal('300.00'))
    db.session.add(k1)

    # Transaction 1: created today
    now = datetime.now(timezone.utc)
    txn1 = Transaction(
        store_id=store.store_id, customer_id=c1.customer_id, invoice_number="INV-20261011-0001",
        total=Decimal('120.00'), payment_status='paid', created_by_user_id=owner.user_id,
        created_at=now
    )
    db.session.add(txn1)
    db.session.flush()

    ti1 = TransactionItem(txn_id=txn1.txn_id, product_id=p1.product_id, quantity=Decimal('2.0'), unit_price=Decimal('60.00'), line_total=Decimal('120.00'))
    db.session.add(ti1)

    # Transaction 2: with product 3 (NULL cost price)
    txn2 = Transaction(
        store_id=store.store_id, invoice_number="INV-20261011-0002",
        total=Decimal('70.00'), payment_status='paid', created_by_user_id=owner.user_id,
        created_at=now
    )
    db.session.add(txn2)
    db.session.flush()

    ti2 = TransactionItem(txn_id=txn2.txn_id, product_id=p3.product_id, quantity=Decimal('2.0'), unit_price=Decimal('35.00'), line_total=Decimal('70.00'))
    db.session.add(ti2)

    db.session.commit()

    return {
        "store": store, "owner": owner, "helper": helper,
        "p1": p1, "p2": p2, "p3": p3, "c1": c1, "txn1": txn1
    }

def test_tool_stock_query(app, seed_store_data):
    s = seed_store_data["store"]
    res = ToolRouter.execute_read_tool('tool_stock_query', {'product_name': 'Surf Excel'}, s.store_id, 'helper')
    assert res["success"] is True
    assert res["product_found"] is True
    assert res["quantity_on_hand"] == 15.0
    assert "15" in res["reply"]

    # Not found
    res_nf = ToolRouter.execute_read_tool('tool_stock_query', {'product_name': 'Unknown Product'}, s.store_id, 'helper')
    assert res_nf["product_found"] is False

def test_tool_sales_query(app, seed_store_data):
    s = seed_store_data["store"]
    # Helper blocked
    with pytest.raises(RoleForbiddenError):
        ToolRouter.execute_read_tool('tool_sales_query', {'date_range': 'today'}, s.store_id, 'helper')

    # Owner allowed
    res = ToolRouter.execute_read_tool('tool_sales_query', {'date_range': 'today'}, s.store_id, 'owner')
    assert res["success"] is True
    assert res["total_sales"] == 190.0  # 120 + 70
    assert res["bill_count"] == 2

def test_tool_profit_query_excludes_null_cost_price(app, seed_store_data):
    s = seed_store_data["store"]
    # Owner profit query
    res = ToolRouter.execute_read_tool('tool_profit_query', {'date_range': 'today'}, s.store_id, 'owner')
    assert res["success"] is True
    # Txn 1: 2 pkts Surf Excel (rev=120, cost=2*50=100, profit=20)
    # Txn 2: 2 kg Atta (cost is NULL -> excluded)
    assert res["total_revenue"] == 120.0
    assert res["total_cost"] == 100.0
    assert res["total_profit"] == 20.0
    assert res["excluded_items_count"] == 1

def test_tool_low_stock_query(app, seed_store_data):
    s = seed_store_data["store"]
    res = ToolRouter.execute_read_tool('tool_low_stock_query', {}, s.store_id, 'helper')
    assert res["success"] is True
    # Sugar (3.0) and Loose Atta (2.0) are <= 5.0
    assert res["count"] == 2
    item_names = [i["name"] for i in res["items"]]
    assert "Sugar M-30" in item_names
    assert "Loose Wheat Atta" in item_names

def test_tool_khata_balance_consistent_visibility(app, seed_store_data):
    s = seed_store_data["store"]
    # Helper is blocked
    with pytest.raises(RoleForbiddenError):
        ToolRouter.execute_read_tool('tool_khata_balance', {'customer_name': 'Anil'}, s.store_id, 'helper')

    # Owner can see balance
    res = ToolRouter.execute_read_tool('tool_khata_balance', {'customer_name': 'Anil'}, s.store_id, 'owner')
    assert res["success"] is True
    assert res["balance"] == 300.0
    assert "300" in res["reply"]

def test_tool_cart_summary(app, seed_store_data):
    s = seed_store_data["store"]
    # Empty cart
    res_empty = ToolRouter.execute_read_tool('tool_cart_summary', {}, s.store_id, 'helper')
    assert res_empty["has_cart"] is False

    # Create draft
    draft = DraftBill(
        draft_bill_id="draft_cart_01",
        store_id=s.store_id,
        line_items_json=json.dumps([{"name": "Surf Excel", "quantity": 1, "unit": "packet", "line_total": 60.0}]),
        subtotal=Decimal('60.00'),
        total=Decimal('60.00')
    )
    db.session.add(draft)
    db.session.commit()

    res_draft = ToolRouter.execute_read_tool(
        'tool_cart_summary', {}, s.store_id, 'helper', active_draft_bill_id='draft_cart_01'
    )
    assert res_draft["has_cart"] is True
    assert res_draft["total"] == 60.0

def test_tool_last_bill(app, seed_store_data):
    s = seed_store_data["store"]
    res = ToolRouter.execute_read_tool('tool_last_bill', {}, s.store_id, 'helper')
    assert res["success"] is True
    assert res["bill_found"] is True
    assert res["transaction"]["invoice_number"] == "INV-20261011-0002"

def test_tool_top_products(app, seed_store_data):
    s = seed_store_data["store"]
    res = ToolRouter.execute_read_tool('tool_top_products', {'date_range': 'today'}, s.store_id, 'owner')
    assert res["success"] is True
    assert len(res["products"]) >= 1
    # Surf Excel revenue is 120, Loose Atta revenue is 70
    assert res["products"][0]["name"] == "Surf Excel 500g"

def test_tool_list_udhaar_customers(app, seed_store_data):
    s = seed_store_data["store"]
    res = ToolRouter.execute_read_tool('tool_list_udhaar_customers', {}, s.store_id, 'owner')
    assert res["success"] is True
    assert res["total_customers"] == 1
    assert res["total_receivable"] == 300.0
    assert res["customers"][0]["name"] == "Anil Patil"

def test_date_range_definitions():
    # last_3_days
    s_3, e_3, lbl_3 = resolve_date_range('last_3_days')
    # Duration must span ~3 full days (diff >= 2.9 days)
    diff_days = (e_3 - s_3).total_seconds() / 86400
    assert 2.9 <= diff_days <= 3.1
    assert "3" in lbl_3["hi"]

    # last_7_days
    s_7, e_7, lbl_7 = resolve_date_range('last_7_days')
    diff_7 = (e_7 - s_7).total_seconds() / 86400
    assert 6.9 <= diff_7 <= 7.1

def test_amount_words_and_validation():
    # 500 in Hindi
    w_hi = amount_to_words(Decimal('500'), 'hi')
    assert "paanch sau" in w_hi

    # 1250 in English
    w_en = amount_to_words(Decimal('1250'), 'en')
    assert "one thousand two hundred fifty" in w_en

    # Validation
    formatted = validate_and_format_amount(Decimal('500'), 'hi')
    assert "Rs 500 (paanch sau rupaye)" in formatted

    # Disallow <= 0
    with pytest.raises(ValueError):
        validate_and_format_amount(Decimal('0'), 'hi')

    # Disallow > 100,000 cap
    with pytest.raises(ValueError):
        validate_and_format_amount(Decimal('100001'), 'hi')
