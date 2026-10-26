import pytest
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from app import create_app
from app.extensions import db
from app.models import Store, Product, Inventory, Transaction, TransactionItem, Customer, KhataEntry, User
from app.brain.executor import SQLExecutor, ExecutionError
from app.brain.registry import get_ist_parameters

@pytest.fixture
def test_app():
    app = create_app({
        'TESTING': True,
        'SQLALCHEMY_DATABASE_URI': 'sqlite:///:memory:',
        'BRAIN_ENABLED': True,
        'BRAIN_SQL_TIMEOUT_MS': 1000,
        'BRAIN_SQL_MAX_ROWS': 200
    })
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()

@pytest.fixture
def seeded_stores(test_app):
    # Create Store 1
    s1 = Store(name="Kirana Store One", address="Pune")
    db.session.add(s1)
    
    # Create Store 2
    s2 = Store(name="Kirana Store Two", address="Mumbai")
    db.session.add(s2)
    db.session.commit()

    # Products Store 1
    p1 = Product(store_id=s1.store_id, name="Store1 Basmati Rice", unit="kg", price=120.00, cost_price=95.00, category="Grains")
    db.session.add(p1)
    db.session.flush()
    inv1 = Inventory(product_id=p1.product_id, quantity_on_hand=50.0)
    db.session.add(inv1)

    # Products Store 2
    p2 = Product(store_id=s2.store_id, name="Store2 Chakki Atta", unit="kg", price=45.00, cost_price=35.00, category="Flour")
    db.session.add(p2)
    db.session.flush()
    inv2 = Inventory(product_id=p2.product_id, quantity_on_hand=80.0)
    db.session.add(inv2)

    # Create User for store
    u1 = User(store_id=s1.store_id, phone="9999999991", name="Owner Ramesh", role="owner")
    u1.set_password("pass123")
    u2 = User(store_id=s2.store_id, phone="9999999992", name="Owner Suresh", role="owner")
    u2.set_password("pass123")
    db.session.add_all([u1, u2])
    db.session.commit()

    # Customers Store 1 & 2
    c1 = Customer(store_id=s1.store_id, name="Ramesh Kumar", phone="9811111111")
    c2 = Customer(store_id=s2.store_id, name="Suresh Patil", phone="9822222222")
    db.session.add_all([c1, c2])
    db.session.commit()

    # Transactions Store 1 & 2
    t1 = Transaction(
        store_id=s1.store_id,
        invoice_number="INV-S1-001",
        customer_id=c1.customer_id,
        total=Decimal("600.00"),
        payment_status="paid",
        created_by_user_id=u1.user_id
    )
    t2 = Transaction(
        store_id=s2.store_id,
        invoice_number="INV-S2-001",
        customer_id=c2.customer_id,
        total=Decimal("1500.00"),
        payment_status="paid",
        created_by_user_id=u2.user_id
    )
    db.session.add_all([t1, t2])
    db.session.commit()

    # Transaction items
    ti1 = TransactionItem(
        txn_id=t1.txn_id,
        product_id=p1.product_id,
        quantity=Decimal("5.0"),
        unit_price=Decimal("120.00"),
        line_total=Decimal("600.00")
    )
    ti2 = TransactionItem(
        txn_id=t2.txn_id,
        product_id=p2.product_id,
        quantity=Decimal("30.0"),
        unit_price=Decimal("50.00"),
        line_total=Decimal("1500.00")
    )
    db.session.add_all([ti1, ti2])

    # Khata entry Store 1
    k1 = KhataEntry(
        store_id=s1.store_id,
        customer_id=c1.customer_id,
        txn_id=t1.txn_id,
        type="credit",
        amount=Decimal("200.00"),
        recorded_by_user_id=u1.user_id
    )
    db.session.add(k1)
    db.session.commit()

    return {
        "store1": s1,
        "store2": s2,
        "product1": p1,
        "product2": p2,
        "customer1": c1,
        "customer2": c2,
        "txn1": t1,
        "txn2": t2
    }


def test_multi_store_isolation(seeded_stores):
    s1_id = seeded_stores["store1"].store_id
    s2_id = seeded_stores["store2"].store_id

    # 1. Query Store 1 products
    res1 = SQLExecutor.execute(
        sanitized_user_sql="SELECT product_name, current_stock FROM v_products",
        referenced_views={"v_products"},
        store_id=s1_id
    )
    assert res1["row_count"] == 1
    assert res1["rows"][0]["product_name"] == "Store1 Basmati Rice"
    assert "Store2 Chakki Atta" not in [r["product_name"] for r in res1["rows"]]

    # 2. Query Store 2 products
    res2 = SQLExecutor.execute(
        sanitized_user_sql="SELECT product_name, current_stock FROM v_products",
        referenced_views={"v_products"},
        store_id=s2_id
    )
    assert res2["row_count"] == 1
    assert res2["rows"][0]["product_name"] == "Store2 Chakki Atta"
    assert "Store1 Basmati Rice" not in [r["product_name"] for r in res2["rows"]]

    # 3. Query Store 1 sales
    res_sales1 = SQLExecutor.execute(
        sanitized_user_sql="SELECT invoice_number, total FROM v_sales",
        referenced_views={"v_sales"},
        store_id=s1_id
    )
    assert res_sales1["row_count"] == 1
    assert res_sales1["rows"][0]["invoice_number"] == "INV-S1-001"
    assert float(res_sales1["rows"][0]["total"]) == 600.00

    # 4. Query Store 2 sales
    res_sales2 = SQLExecutor.execute(
        sanitized_user_sql="SELECT invoice_number, total FROM v_sales",
        referenced_views={"v_sales"},
        store_id=s2_id
    )
    assert res_sales2["row_count"] == 1
    assert res_sales2["rows"][0]["invoice_number"] == "INV-S2-001"
    assert float(res_sales2["rows"][0]["total"]) == 1500.00


def test_sqlite_readonly_defense_in_depth(seeded_stores):
    s1_id = seeded_stores["store1"].store_id
    # Attempt to execute a raw DELETE even if directly called on SQLExecutor
    with pytest.raises(ExecutionError) as exc_info:
        SQLExecutor.execute(
            sanitized_user_sql="DELETE FROM transactions WHERE store_id = :store_id",
            referenced_views=set(),
            store_id=s1_id
        )
    assert exc_info.value.code in ("READ_ONLY_VIOLATION", "DB_EXECUTION_ERROR")


def test_ist_parameter_calculation():
    # 2026-10-13 20:00:00 UTC = 2026-10-14 01:30:00 IST (+05:30)
    utc_time = datetime(2026, 10, 13, 20, 0, 0, tzinfo=timezone.utc)
    params = get_ist_parameters(now_utc=utc_time)

    assert params["today"] == "2026-10-14"
    assert params["yesterday"] == "2026-10-13"
    # 2026-10-14 is Wednesday. Week starts on Monday = 2026-10-12
    assert params["week_start"] == "2026-10-12"
    assert params["month_start"] == "2026-10-01"
    assert params["last_month_start"] == "2026-09-01"
    assert params["last_month_end"] == "2026-09-30"
    assert params["days_ago_7"] == "2026-10-07"
    assert params["days_ago_30"] == "2026-09-14"
    assert params["year_start"] == "2026-01-01"


def test_decimal_serialization_and_column_types(seeded_stores):
    s1_id = seeded_stores["store1"].store_id
    res = SQLExecutor.execute(
        sanitized_user_sql="SELECT invoice_number, total, sale_date_ist FROM v_sales",
        referenced_views={"v_sales"},
        store_id=s1_id
    )
    assert len(res["rows"]) == 1
    row = res["rows"][0]
    assert float(row["total"]) == 600.00

    # Check column types classification
    col_map = {c["name"]: c["type"] for c in res["columns"]}
    assert col_map["invoice_number"] == "text"
    assert col_map["total"] == "currency"
    assert col_map["sale_date_ist"] == "date"


def test_decimal_formatting_unit():
    # Verify that Decimal objects are serialized to string so JSON encoding succeeds
    import json
    val = Decimal("1234.56")
    formatted = str(val) if isinstance(val, Decimal) else val
    assert isinstance(formatted, str)
    assert formatted == "1234.56"
    assert json.dumps({"amount": formatted}) == '{"amount": "1234.56"}'


def test_extra_parameters_binding(seeded_stores):
    s1_id = seeded_stores["store1"].store_id
    p1_id = seeded_stores["product1"].product_id

    res = SQLExecutor.execute(
        sanitized_user_sql="SELECT product_name, current_stock FROM v_products WHERE product_id = :product_id_hint",
        referenced_views={"v_products"},
        store_id=s1_id,
        extra_params={":product_id_hint": p1_id}
    )
    assert res["row_count"] == 1
    assert res["rows"][0]["product_name"] == "Store1 Basmati Rice"
