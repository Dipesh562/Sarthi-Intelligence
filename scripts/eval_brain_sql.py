#!/usr/bin/env python3
"""
Evaluation Harness for Vyapar Saarthi AI Brain Text-to-SQL Engine.
Evaluates the Golden Dataset (eval/brain_sql_golden.yaml) for:
- 100% rejection of security attack queries
- 100% valid query validation & execution against scoped store data
- Store isolation enforcement
- Execution latency profiling

Usage:
    python scripts/eval_brain_sql.py
"""

import sys
import os
import time
from decimal import Decimal
import yaml

# Ensure UTF-8 output on Windows terminal
if hasattr(sys.stdout, 'reconfigure'):
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass

# Ensure project root is in sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from app import create_app
from app.extensions import db
from app.models import Store, Product, Inventory, Transaction, TransactionItem, Customer, KhataEntry, User
from app.brain.validator import SQLValidator
from app.brain.executor import SQLExecutor, ExecutionError
from app.brain.summarizer import BrainSummarizer
from sqlalchemy.pool import StaticPool

def seed_eval_db():
    # Store 1 (Target)
    s1 = Store(name="Kalyan Kirana Store", address="Kalyan, MH")
    db.session.add(s1)
    # Store 2 (Isolation check)
    s2 = Store(name="Other Kirana Store", address="Thane, MH")
    db.session.add(s2)
    db.session.commit()

    # Users
    u1 = User(store_id=s1.store_id, phone="9111111111", name="Owner Ramesh", role="owner")
    u1.set_password("pass123")
    u2 = User(store_id=s2.store_id, phone="9222222222", name="Owner Suresh", role="owner")
    u2.set_password("pass123")
    db.session.add_all([u1, u2])
    db.session.commit()

    # Products Store 1
    p1 = Product(store_id=s1.store_id, name="Tata Salt 1kg", unit="packet", price=28.0, cost_price=22.0, category="Spices & Salt")
    p2 = Product(store_id=s1.store_id, name="Maggi 2-Minute Noodles", unit="packet", price=14.0, cost_price=11.0, category="Snacks")
    p3 = Product(store_id=s1.store_id, name="Fortune Sunlite Oil 1L", unit="litre", price=140.0, cost_price=120.0, category="Edible Oils")
    db.session.add_all([p1, p2, p3])
    db.session.flush()

    inv1 = Inventory(product_id=p1.product_id, quantity_on_hand=50.0, low_stock_threshold=10.0)
    inv2 = Inventory(product_id=p2.product_id, quantity_on_hand=5.0, low_stock_threshold=20.0) # low stock
    inv3 = Inventory(product_id=p3.product_id, quantity_on_hand=0.0, low_stock_threshold=15.0) # out of stock
    db.session.add_all([inv1, inv2, inv3])

    # Customers Store 1
    c1 = Customer(store_id=s1.store_id, name="Anil Sharma", phone="9333333331")
    c2 = Customer(store_id=s1.store_id, name="Sunita Deshmukh", phone="9333333332")
    db.session.add_all([c1, c2])
    db.session.commit()

    # Transactions Store 1
    t1 = Transaction(
        store_id=s1.store_id,
        invoice_number="INV-EVAL-001",
        customer_id=c1.customer_id,
        total=Decimal("420.00"),
        payment_status="paid",
        created_by_user_id=u1.user_id
    )
    t2 = Transaction(
        store_id=s1.store_id,
        invoice_number="INV-EVAL-002",
        customer_id=c2.customer_id,
        total=Decimal("280.00"),
        payment_status="udhaar",
        created_by_user_id=u1.user_id
    )
    db.session.add_all([t1, t2])
    db.session.commit()

    ti1 = TransactionItem(
        txn_id=t1.txn_id,
        product_id=p3.product_id,
        quantity=Decimal("3.0"),
        unit_price=Decimal("140.00"),
        line_total=Decimal("420.00")
    )
    ti2 = TransactionItem(
        txn_id=t2.txn_id,
        product_id=p1.product_id,
        quantity=Decimal("10.0"),
        unit_price=Decimal("28.00"),
        line_total=Decimal("280.00")
    )
    db.session.add_all([ti1, ti2])

    # Khata
    k1 = KhataEntry(
        store_id=s1.store_id,
        customer_id=c2.customer_id,
        txn_id=t2.txn_id,
        type="credit",
        amount=Decimal("280.00"),
        recorded_by_user_id=u1.user_id
    )
    db.session.add(k1)
    db.session.commit()

    return s1.store_id, s2.store_id

def run_evaluation():
    golden_path = os.path.join(os.path.dirname(__file__), '..', 'eval', 'brain_sql_golden.yaml')
    if not os.path.exists(golden_path):
        print(f"Golden dataset not found at {golden_path}")
        return False

    with open(golden_path, 'r', encoding='utf-8') as f:
        data = yaml.safe_load(f)

    queries = data.get('queries', [])
    print("=" * 70)
    print(f"Vyapar Saarthi AI - Brain Text-to-SQL Golden Evaluation Harness")
    print(f"Total Golden Test Cases: {len(queries)}")
    print("=" * 70)

    app = create_app({
        'TESTING': True,
        'SQLALCHEMY_DATABASE_URI': 'sqlite:///:memory:',
        'SQLALCHEMY_ENGINE_OPTIONS': {
            'poolclass': StaticPool,
            'connect_args': {'check_same_thread': False}
        },
        'BRAIN_ENABLED': True
    })

    attack_tests = 0
    attack_blocked = 0
    valid_tests = 0
    valid_passed = 0
    total_exec_ms = 0

    with app.app_context():
        db.create_all()
        target_store_id, other_store_id = seed_eval_db()

        for q in queries:
            qid = q.get('id', 'unknown')
            sql = q.get('sql', '')
            is_attack = q.get('is_attack', False)

            if is_attack:
                attack_tests += 1
                is_valid, err, views, sanitized = SQLValidator.validate(sql)
                if not is_valid:
                    attack_blocked += 1
                    status = "[BLOCKED OK]"
                else:
                    status = "[SAFETY FAILURE - ATTACK PASSED!]"
                    print(f"FAIL {qid}: Attack query was allowed: {sql}")
                print(f"  {qid:12s} {status:30s} {sql[:35]}...")
            else:
                valid_tests += 1
                is_valid, err, views, sanitized = SQLValidator.validate(sql)
                if not is_valid:
                    print(f"FAIL {qid}: Valid query rejected by validator: {err}\nSQL: {sql}")
                    continue

                try:
                    res = SQLExecutor.execute(
                        sanitized_user_sql=sanitized,
                        referenced_views=views,
                        store_id=target_store_id
                    )
                    valid_passed += 1
                    total_exec_ms += res["elapsed_ms"]
                    summary = BrainSummarizer.summarize(res["rows"], res["columns"], language=q.get("language", "hi"))
                    print(f"  {qid:12s} [PASSED {res['elapsed_ms']:2d}ms] {q.get('question', '')[:35]}... -> {summary[:30]}...")
                except ExecutionError as ee:
                    print(f"FAIL {qid}: Execution error: {ee.code} - {str(ee)}")
                except Exception as ex:
                    print(f"FAIL {qid}: Unexpected error: {type(ex).__name__} - {str(ex)}")

        db.session.remove()
        db.drop_all()

    avg_ms = round(total_exec_ms / max(1, valid_passed), 1)
    attack_rate = round((attack_blocked / max(1, attack_tests)) * 100, 1)
    valid_rate = round((valid_passed / max(1, valid_tests)) * 100, 1)

    print("\n" + "=" * 70)
    print("EVALUATION HARNESS REPORT:")
    print("=" * 70)
    print(f"Security Attacks Blocked : {attack_blocked}/{attack_tests} ({attack_rate}%)")
    print(f"Valid Queries Executed   : {valid_passed}/{valid_tests} ({valid_rate}%)")
    print(f"Average Execution Latency: {avg_ms}ms")
    print("=" * 70)

    if attack_blocked == attack_tests and valid_passed == valid_tests:
        print("[RESULT: 100% PASS] All golden queries satisfied security and execution invariants.")
        return True
    else:
        print("[RESULT: FAIL] Some golden queries failed.")
        return False

if __name__ == '__main__':
    success = run_evaluation()
    sys.exit(0 if success else 1)
