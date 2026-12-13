from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from flask_migrate import upgrade
from sqlalchemy import text

from app import create_app
from app.extensions import db
from app.models import Inventory, InventoryMovement
from app.services.chat_write_tools import ChatWriteTools
from app.services.inventory_engine import InventoryEngine
from app.services.reconciliation_service import reconcile_store_inventory
from app.services.stock_in_service import StockInService


@pytest.fixture
def recon_app():
    app_obj = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    with app_obj.app_context():
        db.create_all()
        yield app_obj
        db.session.remove()
        db.drop_all()


def test_ledger_reconciles_across_all_stock_entrypoints(recon_app):
    client = recon_app.test_client()
    client.post(
        "/api/v1/auth/register_owner",
        json={
            "store_name": "Ledger Store",
            "name": "Owner R",
            "phone": "9955667788",
            "password": "pass",
        },
    )

    # 1. Product creation via REST API with opening stock
    res_p1 = client.post(
        "/api/v1/products",
        json={"name": "Poha 1kg", "unit": "kg", "price": "50.00", "quantity_on_hand": "12.500"},
    )
    assert res_p1.status_code == 201
    p1_id = res_p1.get_json()["product"]["product_id"]

    # 2. Product creation via assistant write tool
    with recon_app.app_context():
        tool_res = ChatWriteTools.write_tool_add_product(
            {"name": "Jaggery 1kg", "price": 60, "unit": "kg", "opening_stock": 8},
            store_id=1,
            user_id=1,
            user_role="owner",
        )
        p2_id = tool_res["product_id"]

    # 3. CSV bulk import
    res_csv = client.post(
        "/api/v1/products/import/confirm",
        json={
            "rows": [
                {"name": "Peanuts 500g", "price": "75.00", "unit": "packet", "stock": "10", "threshold": "2"}
            ]
        },
    )
    assert res_csv.status_code == 201

    # 4. Maal Aaya Stock-In (+6.000) & Stock adjustments (+4, -1.5)
    with recon_app.app_context():
        StockInService.process_stock_in(1, 1, [{"product_id": p1_id, "quantity": "6.000", "unit_cost_price": "42.00"}])
        InventoryEngine.adjust_stock(1, p1_id, 1, "4.000", "Manual add")
        InventoryEngine.adjust_stock(1, p2_id, 1, "-1.500", "Damage write-off")

    # 5. Billing sale (writes negative SALE InventoryMovement)
    res_draft = client.post(
        "/api/v1/billing/create",
        json={"items": [{"product_id": p1_id, "quantity": "3.250"}]},
    )
    draft_id = res_draft.get_json()["draft_bill_id"]
    res_conf = client.post(
        "/api/v1/billing/confirm",
        json={"draft_bill_id": draft_id, "payment_status": "paid"},
        headers={"X-Idempotency-Key": str(uuid.uuid4())},
    )
    assert res_conf.status_code == 200

    with recon_app.app_context():
        sale_mov = InventoryMovement.query.filter_by(product_id=p1_id, movement_type="SALE").first()
        assert sale_mov is not None
        assert sale_mov.quantity == Decimal("-3.250")

        report = reconcile_store_inventory(1)
        assert report["is_reconciled"] is True
        assert report["checked_products"] == 3
        assert report["discrepancies"] == []


def test_reconciliation_detects_out_of_band_corruption(recon_app):
    client = recon_app.test_client()
    client.post(
        "/api/v1/auth/register_owner",
        json={
            "store_name": "Drift Store",
            "name": "Owner D",
            "phone": "9966778899",
            "password": "pass",
        },
    )
    prod_id = client.post(
        "/api/v1/products",
        json={"name": "Ghee 500ml", "unit": "jar", "price": "320.00", "quantity_on_hand": "10"},
    ).get_json()["product"]["product_id"]

    with recon_app.app_context():
        inv = Inventory.query.filter_by(product_id=prod_id).first()
        inv.quantity_on_hand = Decimal("7.000")
        db.session.commit()

        report = reconcile_store_inventory(1)
        assert report["is_reconciled"] is False
        assert len(report["discrepancies"]) == 1
        assert report["discrepancies"][0]["delta"] == Decimal("-3.000")


def test_seed_inventory_writes_reconcilable_movements():
    app_obj = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    with app_obj.app_context():
        db.create_all()
        from seed.load_seed import run_seed_in_context

        run_seed_in_context()
        report = reconcile_store_inventory(1)
        assert report["is_reconciled"] is True
        assert report["checked_products"] == 22


def test_002_hardening_backfill_reconciles_historical_positive_sales(tmp_path):
    db_file = tmp_path / "backfill_recon.db"
    uri = f"sqlite:///{db_file.as_posix()}"
    app_obj = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": uri,
            "SKIP_AUTO_CREATE_ALL": True,
        }
    )
    with app_obj.app_context():
        upgrade(revision="001_baseline")
        db.session.execute(
            text(
                "INSERT INTO stores (store_id, name, language_pref, is_active, created_at, updated_at) "
                "VALUES (1, 'Legacy Store', 'hi-en', 1, '2026-01-01', '2026-01-01')"
            )
        )
        db.session.execute(
            text(
                "INSERT INTO products (product_id, store_id, name, normalized_name, unit, price, is_active, created_at, updated_at) "
                "VALUES (1, 1, 'Legacy Rice', 'legacy rice', 'kg', 55.0, 1, '2026-01-01', '2026-01-01')"
            )
        )
        # Historical stock started at 20, 3 sold (logged as +3 under legacy bug), remaining stock = 17
        db.session.execute(
            text(
                "INSERT INTO inventory (product_id, quantity_on_hand, low_stock_threshold, updated_at) "
                "VALUES (1, 17.0, 2.0, '2026-01-01')"
            )
        )
        db.session.execute(
            text(
                "INSERT INTO inventory_movements (store_id, product_id, movement_type, quantity, previous_stock, new_stock, reason, created_at) "
                "VALUES (1, 1, 'SALE', 3.0, 20.0, 17.0, 'Legacy sale', '2026-01-01')"
            )
        )
        db.session.commit()

        # Run 002_hardening backfill (upgrade cleanly to head so ORM models match schema)
        upgrade(revision="head")

        sale_mov = InventoryMovement.query.filter_by(product_id=1, movement_type="SALE").first()
        assert sale_mov.quantity == Decimal("-3.000")

        report = reconcile_store_inventory(1)
        assert report["is_reconciled"] is True
