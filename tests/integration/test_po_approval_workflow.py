from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from werkzeug.security import generate_password_hash

from app import create_app
from app.extensions import db
from app.models import Inventory, InventoryMovement, Product, Store, Transaction, User
from app.services.chat_tools import RoleForbiddenError, ToolRouter
from app.services.state_engine import IST_TZ, compute_daily_state_for_store


@pytest.fixture
def app():
    app_obj = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    with app_obj.app_context():
        db.create_all()
        yield app_obj
        db.session.remove()
        db.drop_all()


def test_po_lifecycle_smart_buy_rbac_idempotency_and_isolation(app):
    client = app.test_client()
    client.post(
        "/api/v1/auth/register_owner",
        json={"store_name": "Procure Kirana", "name": "Owner", "phone": "9922000111", "password": "pass"},
    )
    owner = User.query.filter_by(phone="9922000111").one()
    helper = User(store_id=1, name="Helper", phone="9922000222", password_hash=generate_password_hash("pass"), role="helper")
    store2 = Store(name="Other Store", address="Nagpur")
    db.session.add_all([helper, store2])
    db.session.flush()

    p1 = Product(store_id=1, name="Toor Dal 1kg", normalized_name="toor dal 1kg", unit="kg", price=Decimal("160.00"), cost_price=Decimal("135.00"))
    p_other = Product(store_id=store2.store_id, name="Other Product", normalized_name="other product", unit="kg", price=Decimal("50.00"), cost_price=Decimal("40.00"))
    db.session.add_all([p1, p_other])
    db.session.flush()
    db.session.add_all([
        Inventory(product_id=p1.product_id, quantity_on_hand=Decimal("4.000"), low_stock_threshold=Decimal("5.000")),
        Inventory(product_id=p_other.product_id, quantity_on_hand=Decimal("1.000"), low_stock_threshold=Decimal("5.000")),
    ])

    today_ist = datetime.now(IST_TZ).date()
    for d_off in range(8, 0, -1):
        d_ist = today_ist - timedelta(days=d_off)
        ts = datetime(d_ist.year, d_ist.month, d_ist.day, 12, 0, tzinfo=IST_TZ).astimezone(timezone.utc)
        db.session.add(Transaction(store_id=1, invoice_number=f"INV-P-{d_off}", total=Decimal("600.00"), payment_status="paid", created_by_user_id=owner.user_id, created_at=ts))
        db.session.add(InventoryMovement(store_id=1, product_id=p1.product_id, movement_type="SALE", quantity=Decimal("-4.000"), previous_stock=Decimal("20.000"), new_stock=Decimal("16.000"), created_at=ts))
    db.session.commit()
    for d_off in range(8, 0, -1):
        compute_daily_state_for_store(1, target_date=today_ist - timedelta(days=d_off))

    # 1. Create supplier + link SKU (cross-store product link must return 404)
    sup_res = client.post(
        "/api/v1/procurement/suppliers",
        json={"name": "Metro Cash & Carry", "phone_whatsapp": "9876543210", "default_lead_time_days": 2, "min_order_value_inr": "500.00"},
    )
    assert sup_res.status_code == 201
    sup_id = sup_res.get_json()["data"]["id"]

    assert client.post(
        f"/api/v1/procurement/suppliers/{sup_id}/products",
        json={"product_id": p_other.product_id, "quoted_unit_cost": "40.00"},
    ).status_code == 404

    link_res = client.post(
        f"/api/v1/procurement/suppliers/{sup_id}/products",
        json={"product_id": p1.product_id, "quoted_unit_cost": "130.00", "moq_qty": "5.000", "pack_size_multiple": "5.000", "lead_time_days": 2},
    )
    assert link_res.status_code == 200

    # 2. Run Smart Buy API
    sb_res = client.post(
        "/api/v1/procurement/smart-buy",
        json={"budget_inr": "9000.00", "as_of_date": (today_ist - timedelta(days=1)).isoformat()},
    )
    assert sb_res.status_code == 200
    sb_data = sb_res.get_json()["data"]
    assert Decimal(sb_data["recommended_spend_inr"]) <= Decimal("9000.00")
    assert len(sb_data["buy_now_items"]) == 1

    # 3. Create DRAFT PO (X-Idempotency-Key required + idempotent)
    no_key = client.post("/api/v1/procurement/orders", json={"supplier_id": sup_id, "items": [{"product_id": p1.product_id, "ordered_qty": "10.000", "quoted_unit_cost": "130.00"}]})
    assert no_key.status_code in (400, 422)

    po_payload = {"supplier_id": sup_id, "budget_cap_inr": "9000.00", "items": [{"product_id": p1.product_id, "ordered_qty": "10.000", "quoted_unit_cost": "130.00"}]}
    po_res = client.post("/api/v1/procurement/orders", json=po_payload, headers={"X-Idempotency-Key": "po-create-1"})
    assert po_res.status_code == 201
    po_id = po_res.get_json()["data"]["id"]
    assert po_res.get_json()["data"]["status"] == "DRAFT"

    # Unapproved dispatch must fail with 409
    bad_disp = client.post(
        f"/api/v1/procurement/orders/{po_id}/mark-dispatched",
        headers={"X-Idempotency-Key": "disp-early-1"},
    )
    assert bad_disp.status_code == 409

    # 4. HELPER gets 403 on Smart Buy & PO Approve (R-2)
    client.post("/api/v1/auth/logout")
    client.post("/api/v1/auth/login", json={"phone": "9922000222", "password": "pass"})
    assert client.post("/api/v1/procurement/smart-buy", json={"budget_inr": "5000"}).status_code == 403
    assert client.post(f"/api/v1/procurement/orders/{po_id}/approve", headers={"X-Idempotency-Key": "helper-try"}).status_code == 403

    with pytest.raises(RoleForbiddenError):
        ToolRouter.execute("tool_smart_buy_plan", {"budget_inr": "5000"}, store_id=1, user_id=helper.user_id, user_role="helper")

    # 5. OWNER approves with X-Idempotency-Key + replay + dispatch
    client.post("/api/v1/auth/logout")
    client.post("/api/v1/auth/login", json={"phone": "9922000111", "password": "pass"})

    app_1 = client.post(
        f"/api/v1/procurement/orders/{po_id}/approve",
        json={"lang": "hi"},
        headers={"X-Idempotency-Key": "po-approve-1"},
    )
    assert app_1.status_code == 200
    app_data = app_1.get_json()["data"]
    assert app_data["order"]["status"] == "APPROVED"
    assert app_data["wa_me_url"].startswith("https://wa.me/919876543210?text=")
    assert app_data["ondc_stub"]["mode"] == "OFFLINE_STUB_ONLY"

    app_replay = client.post(
        f"/api/v1/procurement/orders/{po_id}/approve",
        json={"lang": "hi"},
        headers={"X-Idempotency-Key": "po-approve-1"},
    )
    assert app_replay.status_code == 200
    assert app_replay.headers.get("X-Idempotency-Replay") == "true"

    disp_ok = client.post(
        f"/api/v1/procurement/orders/{po_id}/mark-dispatched",
        headers={"X-Idempotency-Key": "po-dispatch-1"},
    )
    assert disp_ok.status_code == 200
    assert disp_ok.get_json()["data"]["status"] == "DISPATCHED"

    # Voice tool works read-only for owner
    tool_res = ToolRouter.execute("tool_smart_buy_plan", {"budget_inr": "9000"}, store_id=1, user_id=owner.user_id, user_role="owner")
    assert tool_res["status"] == "success"

    # UI modal presence check
    html = Path("app/templates/index.html").read_text(encoding="utf-8")
    assert "smartBuyModal" in html
    assert "approveAndSendSmartBuyPO" in html
