from __future__ import annotations

import threading
import uuid
from decimal import Decimal

import pytest

from app import create_app
from app.extensions import db
from app.models import IdempotencyKey, Inventory, KhataEntry, Transaction


@pytest.fixture
def file_app(tmp_path):
    db_file = tmp_path / "idem_test.db"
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


@pytest.fixture
def client(file_app):
    return file_app.test_client()


def _setup_store_and_draft(client, stock="10"):
    res_reg = client.post(
        "/api/v1/auth/register_owner",
        json={
            "store_name": "Idem Kirana",
            "name": "Owner I",
            "phone": "9911223344",
            "password": "pass",
        },
    )
    assert res_reg.status_code == 201

    res_p = client.post(
        "/api/v1/products",
        json={"name": "Sugar", "unit": "kg", "price": "45.00", "quantity_on_hand": stock},
    )
    assert res_p.status_code == 201
    prod_id = res_p.get_json()["product"]["product_id"]

    res_c = client.post(
        "/api/v1/customers",
        json={"name": "Ramesh", "phone": "9876500001"},
    )
    assert res_c.status_code == 201
    cust_id = res_c.get_json()["customer"]["customer_id"]

    res_d = client.post(
        "/api/v1/billing/create",
        json={"customer_id": cust_id, "items": [{"product_id": prod_id, "quantity": 2}]},
    )
    assert res_d.status_code == 201
    return prod_id, cust_id, res_d.get_json()["draft_bill_id"]


def test_missing_idempotency_key_returns_400(client):
    _, _, draft_id = _setup_store_and_draft(client)
    res = client.post(
        "/api/v1/billing/confirm",
        json={"draft_bill_id": draft_id, "payment_status": "paid"},
    )
    assert res.status_code == 400
    assert res.get_json()["error"]["code"] == "VALIDATION_ERROR"


def test_header_idempotency_replay_and_409_conflict(client, file_app):
    prod_id, cust_id, draft_id = _setup_store_and_draft(client, stock="10")
    key = str(uuid.uuid4())
    payload = {"draft_bill_id": draft_id, "payment_status": "udhaar", "customer_id": cust_id}

    res1 = client.post(
        "/api/v1/billing/confirm",
        json=payload,
        headers={"X-Idempotency-Key": key},
    )
    assert res1.status_code == 200
    txn_id = res1.get_json()["txn_id"]

    # Identical retry returns cached response without touching inventory again
    res2 = client.post(
        "/api/v1/billing/confirm",
        json=payload,
        headers={"X-Idempotency-Key": key},
    )
    assert res2.status_code == 200
    assert res2.headers.get("X-Idempotency-Replay") == "true"
    assert res2.get_json()["txn_id"] == txn_id

    # Payload mismatch with SAME key must return 409 IDEMPOTENCY_CONFLICT
    res_conflict = client.post(
        "/api/v1/billing/confirm",
        json={"draft_bill_id": draft_id, "payment_status": "paid", "customer_id": cust_id},
        headers={"X-Idempotency-Key": key},
    )
    assert res_conflict.status_code == 409
    assert res_conflict.get_json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"

    with file_app.app_context():
        inv = Inventory.query.filter_by(product_id=prod_id).first()
        assert inv.quantity_on_hand == Decimal("8.000")
        assert IdempotencyKey.query.filter_by(idempotency_key=key).count() == 1


def test_payments_db_idempotency_and_conflict(client, file_app):
    _, cust_id, draft_id = _setup_store_and_draft(client, stock="10")
    confirm_res = client.post(
        "/api/v1/billing/confirm",
        json={"draft_bill_id": draft_id, "payment_status": "udhaar", "customer_id": cust_id},
        headers={"X-Idempotency-Key": str(uuid.uuid4())},
    )
    assert confirm_res.status_code == 200

    pay_key = str(uuid.uuid4())
    pay_res1 = client.post(
        "/api/v1/payments",
        json={"customer_id": cust_id, "amount": "50.00"},
        headers={"X-Idempotency-Key": pay_key},
    )
    assert pay_res1.status_code == 200
    assert pay_res1.get_json()["new_balance"] == 40.0

    # Simulate fresh worker / process restart by building a second Flask app on the same SQLite DB
    fresh_app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": file_app.config["SQLALCHEMY_DATABASE_URI"],
        }
    )
    fresh_client = fresh_app.test_client()
    login_res = fresh_client.post(
        "/api/v1/auth/login",
        json={"phone": "9911223344", "password": "pass"},
    )
    assert login_res.status_code == 200

    pay_res2 = fresh_client.post(
        "/api/v1/payments",
        json={"customer_id": cust_id, "amount": "50.00"},
        headers={"X-Idempotency-Key": pay_key},
    )
    assert pay_res2.status_code == 200
    assert pay_res2.headers.get("X-Idempotency-Replay") == "true"
    assert pay_res2.get_json()["entry_id"] == pay_res1.get_json()["entry_id"]

    # Payload mismatch on payments returns 409
    pay_conflict = fresh_client.post(
        "/api/v1/payments",
        json={"customer_id": cust_id, "amount": "60.00"},
        headers={"X-Idempotency-Key": pay_key},
    )
    assert pay_conflict.status_code == 409
    assert pay_conflict.get_json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"

    with file_app.app_context():
        assert KhataEntry.query.filter_by(customer_id=cust_id, type="payment").count() == 1


def test_five_concurrent_identical_confirms_create_one_bill(file_app):
    seed_client = file_app.test_client()
    prod_id, cust_id, draft_id = _setup_store_and_draft(seed_client, stock="10")
    idem_key = f"conc-{uuid.uuid4()}"
    payload = {"draft_bill_id": draft_id, "payment_status": "paid"}

    barrier = threading.Barrier(5)
    results = []
    lock = threading.Lock()

    def worker():
        c = file_app.test_client()
        c.post("/api/v1/auth/login", json={"phone": "9911223344", "password": "pass"})
        barrier.wait(timeout=10)
        resp = c.post(
            "/api/v1/billing/confirm",
            json=payload,
            headers={"X-Idempotency-Key": idem_key},
        )
        with lock:
            results.append((resp.status_code, resp.get_json()))

    threads = [threading.Thread(target=worker) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=20)

    assert len(results) == 5
    statuses = [r[0] for r in results]
    assert statuses == [200, 200, 200, 200, 200]
    txn_ids = {r[1]["txn_id"] for r in results}
    assert len(txn_ids) == 1

    with file_app.app_context():
        assert Transaction.query.count() == 1
        inv = Inventory.query.filter_by(product_id=prod_id).first()
        assert inv.quantity_on_hand == Decimal("8.000")
