from decimal import Decimal
from pathlib import Path
from flask_migrate import upgrade as alembic_upgrade, downgrade as alembic_downgrade, stamp as alembic_stamp, current as alembic_current
from sqlalchemy import create_engine, inspect, text

from app import create_app
from app.extensions import db


def test_alembic_empty_db_upgrade_downgrade_upgrade(tmp_path):
    db_file = tmp_path / "empty_mig.db"
    uri = f"sqlite:///{db_file.as_posix()}"

    app = create_app(
        {
            "TESTING": False,
            "SKIP_AUTO_CREATE_ALL": True,
            "SEED_DEMO": False,
            "SQLALCHEMY_DATABASE_URI": uri,
        }
    )
    migrations_dir = str(Path(__file__).resolve().parents[2] / "migrations")

    with app.app_context():
        # 1. Upgrade from empty DB to head
        alembic_upgrade(directory=migrations_dir, revision="head")
        insp = inspect(db.engine)
        tables = set(insp.get_table_names())
        assert "stores" in tables
        assert "idempotency_keys" in tables
        assert "rate_limit_entries" in tables
        draft_cols = {c["name"] for c in insp.get_columns("draft_bills")}
        assert {"disambiguation_state", "session_context", "updated_at"}.issubset(draft_cols)

        # 2. Downgrade all the way to base
        alembic_downgrade(directory=migrations_dir, revision="base")
        insp2 = inspect(db.engine)
        remaining = set(insp2.get_table_names()) - {"alembic_version"}
        assert not remaining, f"Expected empty DB after downgrade base, got {remaining}"

        # 3. Re-upgrade to head cleanly
        alembic_upgrade(directory=migrations_dir, revision="head")
        insp3 = inspect(db.engine)
        assert "idempotency_keys" in set(insp3.get_table_names())
        db.engine.dispose()


def test_alembic_stamp_baseline_and_upgrade_on_create_all_db_with_backfill(tmp_path):
    db_file = tmp_path / "legacy_create_all.db"
    uri = f"sqlite:///{db_file.as_posix()}"

    # Build a pre-hardening 001_baseline DB directly via 001 upgrade then strip alembic_version
    # to simulate a legacy db.create_all() database with positive SALE movement & unlogged stock.
    app = create_app(
        {
            "TESTING": False,
            "SKIP_AUTO_CREATE_ALL": True,
            "SEED_DEMO": False,
            "SQLALCHEMY_DATABASE_URI": uri,
        }
    )
    migrations_dir = str(Path(__file__).resolve().parents[2] / "migrations")

    with app.app_context():
        alembic_upgrade(directory=migrations_dir, revision="001_baseline")
        with db.engine.begin() as conn:
            conn.execute(text("DELETE FROM alembic_version"))
            conn.execute(text("INSERT INTO stores (store_id, name, language_pref, is_active, created_at, updated_at) VALUES (1, 'Legacy Kirana', 'hi', 1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"))
            conn.execute(text("INSERT INTO products (product_id, store_id, name, normalized_name, unit, price, is_active, created_at, updated_at) VALUES (1, 1, 'Sugar 1kg', 'sugar 1kg', 'kg', 45.00, 1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"))
            # Legacy stock = 8.000, with 1 positive SALE movement (+2.000) and NO opening movement
            conn.execute(text("INSERT INTO inventory (product_id, quantity_on_hand, low_stock_threshold, updated_at) VALUES (1, 8.000, 2.000, CURRENT_TIMESTAMP)"))
            conn.execute(text("INSERT INTO inventory_movements (store_id, product_id, movement_type, quantity, previous_stock, new_stock, reason, created_at) VALUES (1, 1, 'SALE', 2.000, 10.000, 8.000, 'Legacy Sale', CURRENT_TIMESTAMP)"))

        # Stamp 001_baseline and upgrade through 002_hardening+
        alembic_stamp(directory=migrations_dir, revision="001_baseline")
        alembic_upgrade(directory=migrations_dir, revision="head")

        with db.engine.connect() as conn:
            sale_qty = conn.execute(text("SELECT quantity FROM inventory_movements WHERE movement_type = 'SALE'")).scalar()
            assert Decimal(str(sale_qty)) == Decimal("-2.000")

            total_moves = conn.execute(text("SELECT SUM(quantity) FROM inventory_movements WHERE product_id = 1")).scalar()
            assert Decimal(str(total_moves)) == Decimal("8.000")

            insp = inspect(db.engine)
            assert "idempotency_keys" in set(insp.get_table_names())
            syn_uniques = {uc["name"] for uc in insp.get_unique_constraints("product_synonyms")}
            assert "uq_synonym_store_term_product" in syn_uniques
            khata_indexes = {ix["name"] for ix in insp.get_indexes("khata_entries")}
            assert "ix_khata_store_customer_created" in khata_indexes
            tables_head = set(insp.get_table_names())
            assert "lost_sales" in tables_head
            assert "margin_alerts" in tables_head
            mov_cols = {c["name"] for c in insp.get_columns("inventory_movements")}
            assert {"unit_cost_price", "supplier_name", "source"}.issubset(mov_cols)
            pcl_cols = {c["name"] for c in insp.get_columns("price_change_log")}
            assert {"change_type", "cost_price_old", "cost_price_new"}.issubset(pcl_cols)
            assert "daily_sku_states" in tables_head
            dss_uniques = {uc["name"] for uc in insp.get_unique_constraints("daily_sku_states")}
            assert "uq_daily_sku_state" in dss_uniques
            dss_cols = {c["name"] for c in insp.get_columns("daily_sku_states")}
            assert {
                "rolling_7d_velocity",
                "rolling_14d_velocity",
                "censored_daily_velocity",
                "days_until_stockout",
                "forecast_model_used",
            }.issubset(dss_cols)
            assert "demand_forecast_logs" in tables_head
            assert "copilot_recommendations" in tables_head
            assert {"suppliers", "supplier_products", "purchase_orders", "purchase_order_items"}.issubset(tables_head)
        db.engine.dispose()
