from __future__ import annotations

import ast
import json
from decimal import Decimal
from pathlib import Path

import pytest

from app import create_app
from app.extensions import db
from app.models import DraftBill, Transaction
from app.utils.decimal_math import (
    DecimalJSONProvider,
    money_str,
    qty_str,
    to_money,
    to_qty,
)

FINANCIAL_AND_QTY_PATHS = [
    "app/utils/decimal_math.py",
    "app/models/draft_bill.py",
    "app/models/inventory.py",
    "app/models/price_change_log.py",
    "app/services/billing_engine.py",
    "app/services/inventory_engine.py",
    "app/services/khata_engine.py",
    "app/services/chat_cart_engine.py",
    "app/services/chat_tools.py",
    "app/services/chat_write_tools.py",
    "app/services/chat_formatters.py",
    "app/services/query_router.py",
    "app/routes/billing.py",
    "app/routes/payments.py",
    "app/routes/customers.py",
    "app/routes/products.py",
    "app/routes/inventory.py",
    "app/routes/inventory_csv.py",
    "app/routes/sales.py",
    "app/routes/alerts.py",
    "app/routes/receipts.py",
]


@pytest.fixture
def app():
    app_obj = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    with app_obj.app_context():
        db.create_all()
        yield app_obj
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


def test_decimal_math_helpers_precision():
    assert to_money(to_qty("0.25") * to_money("43.50")) == Decimal("10.88")
    assert to_money("0.10") + to_money("0.20") == Decimal("0.30")
    assert money_str("43.5") == "43.50"
    assert qty_str("2.000") == "2"
    assert qty_str("0.250") == "0.25"


def test_decimal_json_provider_preserves_precision(app):
    provider = DecimalJSONProvider(app)
    payload = {
        "subtotal": Decimal("10.88"),
        "qty": Decimal("0.250"),
        "nested": [{"price": Decimal("43.50")}],
        "ok": True,
    }
    raw = provider.dumps(payload)
    assert "10.88" in raw
    parsed = json.loads(raw)
    assert parsed["subtotal"] == 10.88
    assert parsed["qty"] == 0.25
    assert parsed["nested"][0]["price"] == 43.5


def test_no_float_calls_in_financial_or_quantity_paths():
    root = Path(__file__).resolve().parents[2]
    offenders = []
    for rel_path in FINANCIAL_AND_QTY_PATHS:
        full_path = root / rel_path
        tree = ast.parse(full_path.read_text(encoding="utf-8"), filename=rel_path)
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "float"
            ):
                offenders.append(f"{rel_path}:{node.lineno}")
    assert offenders == [], f"Forbidden float() calls found: {offenders}"


def test_billing_fractional_decimal_end_to_end(client, app):
    res_reg = client.post(
        "/api/v1/auth/register_owner",
        json={
            "store_name": "Decimal Store",
            "name": "Owner D",
            "phone": "9888811111",
            "password": "pass",
        },
    )
    assert res_reg.status_code == 201

    res_prod = client.post(
        "/api/v1/products",
        json={
            "name": "Loose Almond",
            "unit": "kg",
            "price": "43.50",
            "quantity_on_hand": "5.000",
        },
    )
    assert res_prod.status_code == 201
    prod_id = res_prod.get_json()["product"]["product_id"]

    res_draft = client.post(
        "/api/v1/billing/create",
        json={"items": [{"product_id": prod_id, "quantity": "0.25"}]},
    )
    assert res_draft.status_code == 201
    draft_data = res_draft.get_json()
    assert draft_data["subtotal"] == 10.88
    assert draft_data["total"] == 10.88
    draft_id = draft_data["draft_bill_id"]

    with app.app_context():
        draft_row = db.session.get(DraftBill, draft_id)
        assert draft_row.subtotal == Decimal("10.88")
        assert '"10.88"' not in draft_row.line_items_json
        raw_items = json.loads(draft_row.line_items_json)
        assert raw_items[0]["line_total"] == 10.88

    res_confirm = client.post(
        "/api/v1/billing/confirm",
        json={
            "draft_bill_id": draft_id,
            "payment_status": "paid",
            "idempotency_key": "dec-e2e-1",
        },
    )
    assert res_confirm.status_code == 200
    conf = res_confirm.get_json()
    assert conf["total"] == 10.88

    with app.app_context():
        txn = db.session.get(Transaction, conf["txn_id"])
        assert txn.total == Decimal("10.88")
