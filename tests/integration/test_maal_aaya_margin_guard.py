from __future__ import annotations

import ast
import uuid
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import pytest

from werkzeug.security import generate_password_hash

from app import create_app
from app.extensions import db
from app.models import ChatSession, Inventory, InventoryMovement, MarginAlert, PriceChangeLog, Product, Store, User
from app.services.chat_tools import ToolRouter
from app.services.chat_write_tools import ChatWriteTools
from app.services.reconciliation_service import reconcile_store_inventory
from config import Config


@pytest.fixture
def app():
    app_obj = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    with app_obj.app_context():
        db.create_all()
        yield app_obj
        db.session.remove()
        db.drop_all()


def _register_and_seed(app, client):
    client.post(
        "/api/v1/auth/register_owner",
        json={"store_name": "Maal Store A", "name": "Owner A", "phone": "9000011111", "password": "pass"},
    )
    p = Product(
        store_id=1,
        name="Fortune Oil 1L",
        normalized_name="fortune oil 1l",
        unit="packet",
        price=Decimal("150.00"),
        cost_price=Decimal("120.00"),
        is_active=True,
    )
    db.session.add(p)
    db.session.flush()
    db.session.add(Inventory(product_id=p.product_id, quantity_on_hand=Decimal("10.000"), low_stock_threshold=Decimal("5.000")))
    db.session.add(
        InventoryMovement(
            store_id=1,
            product_id=p.product_id,
            movement_type="STOCK_IN",
            quantity=Decimal("10.000"),
            previous_stock=Decimal("0.000"),
            new_stock=Decimal("10.000"),
            reason="Opening stock",
        )
    )
    # Create helper user in Store 1 and Store B product for RBAC & isolation tests
    helper = User(store_id=1, name="Helper A", phone="9000022222", password_hash=generate_password_hash("pass"), role="helper")
    store_b = Store(name="Maal Store B")
    db.session.add_all([helper, store_b])
    db.session.flush()
    p_b = Product(store_id=store_b.store_id, name="Store B Sugar", normalized_name="store b sugar", unit="kg", price=Decimal("45.00"), is_active=True)
    db.session.add(p_b)
    db.session.flush()
    db.session.add(Inventory(product_id=p_b.product_id, quantity_on_hand=Decimal("5.000"), low_stock_threshold=Decimal("1.000")))
    db.session.commit()
    return p.product_id, helper.user_id, p_b.product_id


def test_no_float_in_stock_in_service_or_intelligence_models():
    for path_str in ("app/services/stock_in_service.py", "app/models/intelligence.py"):
        tree = ast.parse(Path(path_str).read_text(encoding="utf-8"))
        float_calls = [
            node.lineno
            for node in ast.walk(tree)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "float"
        ]
        assert float_calls == [], f"Unexpected float() in {path_str}: {float_calls}"


def test_stock_in_idempotency_margin_guard_alerts_and_reconcile(app):
    client = app.test_client()
    p_id, helper_id, p_b_id = _register_and_seed(app, client)

    idem_key = str(uuid.uuid4())
    payload = {
        "items": [{"product_id": p_id, "quantity": "24.000", "unit_cost_price": "135.00", "supplier_name": "Metro Cash"}],
        "source": "touch",
    }

    res = client.post("/api/v1/inventory/stock-in", json=payload, headers={"X-Idempotency-Key": idem_key})
    assert res.status_code == 201
    body = res.get_json()
    assert body["success"] is True
    assert body["meta"]["request_id"]
    assert Decimal(str(body["data"]["movements"][0]["new_stock"])) == Decimal("34.000")
    assert len(body["data"]["margin_alerts"]) == 1
    alert_data = body["data"]["margin_alerts"][0]
    assert Decimal(str(alert_data["new_margin_pct"])) == Decimal("10.00")
    assert Decimal(str(alert_data["suggested_selling_price"])) == Decimal("169.00")

    # Never auto-mutates selling price (R-2)
    prod = db.session.get(Product, p_id)
    assert prod.price == Decimal("150.00")
    assert prod.cost_price == Decimal("135.00")

    # Logs PriceChangeLog with COST change_type
    pcl = PriceChangeLog.query.filter_by(store_id=1, product_id=p_id, change_type="COST").first()
    assert pcl is not None
    assert pcl.cost_price_old == Decimal("120.00")
    assert pcl.cost_price_new == Decimal("135.00")

    # Idempotent replay returns same result without double stock increment
    res_replay = client.post("/api/v1/inventory/stock-in", json=payload, headers={"X-Idempotency-Key": idem_key})
    assert res_replay.status_code == 201
    assert db.session.get(Inventory, p_id).quantity_on_hand == Decimal("34.000")

    # Idempotency conflict on changed payload
    res_conflict = client.post(
        "/api/v1/inventory/stock-in",
        json={"items": [{"product_id": p_id, "quantity": "10.000", "unit_cost_price": "135.00"}]},
        headers={"X-Idempotency-Key": idem_key},
    )
    assert res_conflict.status_code == 409

    # Ledger reconciles cleanly (SUM(movements) == quantity_on_hand)
    assert reconcile_store_inventory(1)["is_reconciled"] is True

    # Alerts endpoint exposes margin_alerts for owner
    alerts_res = client.get("/api/v1/alerts")
    assert alerts_res.status_code == 200
    assert len(alerts_res.get_json()["margin_alerts"]) == 1

    # Validation: cost <= 0 -> 422, cross-store -> 404
    bad_cost = client.post(
        "/api/v1/inventory/stock-in",
        json={"items": [{"product_id": p_id, "quantity": "5", "unit_cost_price": "0"}]},
        headers={"X-Idempotency-Key": str(uuid.uuid4())},
    )
    assert bad_cost.status_code == 422

    cross = client.post(
        "/api/v1/inventory/stock-in",
        json={"items": [{"product_id": p_b_id, "quantity": "5", "unit_cost_price": "40"}]},
        headers={"X-Idempotency-Key": str(uuid.uuid4())},
    )
    assert cross.status_code == 404

    # Feature flag suppresses new MarginAlert creation
    with patch.object(Config, "ENABLE_MARGIN_GUARD", False):
        res_no_guard = client.post(
            "/api/v1/inventory/stock-in",
            json={"items": [{"product_id": p_id, "quantity": "1", "unit_cost_price": "160.00"}]},
            headers={"X-Idempotency-Key": str(uuid.uuid4())},
        )
        assert res_no_guard.status_code == 201
        assert res_no_guard.get_json()["data"]["margin_alerts"] == []


def test_stock_in_rbac_helper_403_and_voice_never_autocommits(app):
    client = app.test_client()
    p_id, helper_id, _ = _register_and_seed(app, client)

    # Voice "Maal Aaya" only builds a DRAFT without mutating inventory or cost_price
    v_res = client.post("/api/v1/voice/process_bill", json={"transcript": "24 fortune oil aaya rate 135"})
    assert v_res.status_code == 200
    v_data = v_res.get_json()
    assert v_data["status"] == "stock_in_draft"
    assert v_data["draft"]["status"] == "DRAFT"
    assert v_data["draft"]["requires_owner_confirmation"] is True
    assert db.session.get(Inventory, p_id).quantity_on_hand == Decimal("10.000")
    assert db.session.get(Product, p_id).cost_price == Decimal("120.00")

    # Chat tool_stock_in requires confirmation card before execution
    sess = ChatSession(session_id="sess_p2_1", store_id=1, user_id=1, state="idle")
    db.session.add(sess)
    db.session.commit()
    proposal = ChatWriteTools.propose_action(
        sess,
        [{"tool": "tool_stock_in", "params": {"product_name": "Fortune Oil", "quantity": 5, "unit_cost_price": 122}}],
        user_role="owner",
    )
    assert proposal["state"] == "awaiting_confirm"
    assert proposal["is_high_risk"] is True
    assert db.session.get(Inventory, p_id).quantity_on_hand == Decimal("10.000")

    # HELPER blocked on REST endpoint (403) and ToolRouter
    helper_client = app.test_client()
    login_res = helper_client.post("/api/v1/auth/login", json={"phone": "9000022222", "password": "pass"})
    assert login_res.status_code == 200
    h_res = helper_client.post(
        "/api/v1/inventory/stock-in",
        json={"items": [{"product_id": p_id, "quantity": "2", "unit_cost_price": "120"}]},
        headers={"X-Idempotency-Key": str(uuid.uuid4())},
    )
    assert h_res.status_code == 403
    with pytest.raises(Exception):
        ToolRouter.check_role("tool_stock_in", {}, "helper")
