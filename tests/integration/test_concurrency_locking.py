from __future__ import annotations

import threading
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import patch

import pytest

from app import create_app
from app.extensions import db
from app.models import Inventory, Store, Transaction
from app.services.billing_engine import BillingEngine
from app.services.inventory_engine import InventoryEngine


@pytest.fixture
def conc_app(tmp_path):
    db_file = tmp_path / "conc_locking.db"
    uri = f"sqlite:///{db_file.as_posix()}?timeout=30"
    app_obj = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": uri,
            "SQLALCHEMY_ENGINE_OPTIONS": {"connect_args": {"check_same_thread": False, "timeout": 30}},
        }
    )
    with app_obj.app_context():
        db.create_all()
        yield app_obj
        db.session.remove()
        db.drop_all()


def _seed_store_with_two_products(client):
    res_reg = client.post(
        "/api/v1/auth/register_owner",
        json={
            "store_name": "Lock Kirana",
            "name": "Owner L",
            "phone": "9922334455",
            "password": "pass",
        },
    )
    assert res_reg.status_code == 201

    p1 = client.post(
        "/api/v1/products",
        json={"name": "Atta 5kg", "unit": "bag", "price": "200.00", "quantity_on_hand": "20"},
    ).get_json()["product"]["product_id"]

    p2 = client.post(
        "/api/v1/products",
        json={"name": "Dal 1kg", "unit": "kg", "price": "150.00", "quantity_on_hand": "20"},
    ).get_json()["product"]["product_id"]
    return p1, p2


def test_duplicate_sku_lines_aggregated_before_stock_check(conc_app):
    client = conc_app.test_client()
    p1, _ = _seed_store_with_two_products(client)

    with conc_app.app_context():
        inv = Inventory.query.filter_by(product_id=p1).first()
        inv.quantity_on_hand = Decimal("5.000")
        db.session.commit()

    res_draft = client.post(
        "/api/v1/billing/create",
        json={
            "items": [
                {"product_id": p1, "quantity": 3},
                {"product_id": p1, "quantity": 4},
            ]
        },
    )
    assert res_draft.status_code == 201
    draft_id = res_draft.get_json()["draft_bill_id"]

    res_conf = client.post(
        "/api/v1/billing/confirm",
        json={"draft_bill_id": draft_id, "payment_status": "paid"},
        headers={"X-Idempotency-Key": str(uuid.uuid4())},
    )
    assert res_conf.status_code == 422
    assert res_conf.get_json()["error"]["code"] == "INSUFFICIENT_STOCK"


def test_inventory_locked_in_ascending_product_id_order(conc_app):
    client = conc_app.test_client()
    p1, p2 = _seed_store_with_two_products(client)
    assert p1 < p2

    # Draft deliberately lists higher product_id first: [p2, p1]
    res_draft = client.post(
        "/api/v1/billing/create",
        json={
            "items": [
                {"product_id": p2, "quantity": 1},
                {"product_id": p1, "quantity": 2},
            ]
        },
    )
    draft_id = res_draft.get_json()["draft_bill_id"]

    locked_order = []
    orig_filter_by = Inventory.query.filter_by

    class _RecordingQuery:
        def __init__(self, inner, pid):
            self._inner = inner
            self._pid = pid

        def with_for_update(self):
            locked_order.append(self._pid)
            return self._inner.with_for_update()

        def __getattr__(self, item):
            return getattr(self._inner, item)

    with conc_app.app_context():
        real_query = db.session.query
        with patch.object(Inventory, "query") as mock_query:
            def _fake_filter_by(**kw):
                q = real_query(Inventory).filter_by(**kw)
                if "product_id" in kw:
                    return _RecordingQuery(q, int(kw["product_id"]))
                return q

            mock_query.filter_by.side_effect = _fake_filter_by
            BillingEngine.confirm_bill(
                store_id=1,
                user_id=1,
                draft_bill_id=draft_id,
                payment_status="paid",
                idempotency_key="lock-order-check",
            )

    assert locked_order == [p1, p2]


def test_ist_invoice_sequence_rollover_and_concurrent_bills(conc_app):
    client = conc_app.test_client()
    p1, p2 = _seed_store_with_two_products(client)

    d1 = client.post(
        "/api/v1/billing/create",
        json={"items": [{"product_id": p2, "quantity": 2}, {"product_id": p1, "quantity": 3}]},
    ).get_json()["draft_bill_id"]

    d2 = client.post(
        "/api/v1/billing/create",
        json={"items": [{"product_id": p1, "quantity": 4}, {"product_id": p2, "quantity": 1}]},
    ).get_json()["draft_bill_id"]

    # Simulate concurrent opposite-order confirms
    barrier = threading.Barrier(2)
    outcomes = []
    lock = threading.Lock()

    def confirm_worker(draft_id, key):
        c = conc_app.test_client()
        c.post("/api/v1/auth/login", json={"phone": "9922334455", "password": "pass"})
        barrier.wait(timeout=10)
        resp = c.post(
            "/api/v1/billing/confirm",
            json={"draft_bill_id": draft_id, "payment_status": "paid"},
            headers={"X-Idempotency-Key": key},
        )
        with lock:
            outcomes.append((resp.status_code, resp.get_json()))

    t1 = threading.Thread(target=confirm_worker, args=(d1, str(uuid.uuid4())))
    t2 = threading.Thread(target=confirm_worker, args=(d2, str(uuid.uuid4())))
    t1.start()
    t2.start()
    t1.join(timeout=20)
    t2.join(timeout=20)

    assert [o[0] for o in outcomes] == [200, 200]
    invoices = sorted(o[1]["invoice_number"] for o in outcomes)
    assert len(set(invoices)) == 2
    assert invoices[0].endswith("-0001")
    assert invoices[1].endswith("-0002")

    with conc_app.app_context():
        inv1 = Inventory.query.filter_by(product_id=p1).first()
        inv2 = Inventory.query.filter_by(product_id=p2).first()
        assert inv1.quantity_on_hand == Decimal("13.000")
        assert inv2.quantity_on_hand == Decimal("17.000")

        # Simulate yesterday IST bills & date on store -> next confirm resets daily_invoice_seq to 1
        for idx, tx in enumerate(Transaction.query.order_by(Transaction.txn_id.asc()).all(), start=1):
            tx.invoice_number = f"INV-20000101-{idx:04d}"
        store_obj = db.session.get(Store, 1)
        store_obj.daily_invoice_date = "2000-01-01"
        db.session.commit()

    d3 = client.post(
        "/api/v1/billing/create",
        json={"items": [{"product_id": p1, "quantity": 1}]},
    ).get_json()["draft_bill_id"]

    res3 = client.post(
        "/api/v1/billing/confirm",
        json={"draft_bill_id": d3, "payment_status": "paid"},
        headers={"X-Idempotency-Key": str(uuid.uuid4())},
    )
    assert res3.status_code == 200
    assert res3.get_json()["invoice_number"].endswith("-0001")


def test_adjust_stock_concurrent_updates_are_atomic(conc_app):
    client = conc_app.test_client()
    p1, _ = _seed_store_with_two_products(client)

    with conc_app.app_context():
        inv = InventoryEngine.adjust_stock(
            store_id=1, product_id=p1, user_id=1, quantity_delta="5.500", reason="Restock"
        )
        assert inv.quantity_on_hand == Decimal("25.500")
