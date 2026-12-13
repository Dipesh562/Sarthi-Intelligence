from __future__ import annotations

import os
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from sqlalchemy import text

from app import create_app
from app.extensions import db
from app.middleware.tenant_auth import (
    _apply_pg_rls_on_after_begin,
    rls_store_context,
)


def _load_003_rls():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "migrations" / "versions" / "003_rls.py"
    spec = importlib.util.spec_from_file_location("mig_003_rls", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_003_rls_sql_generation_covers_tenant_tables_and_excludes_auth_tables():
    mod = _load_003_rls()
    up_sql = "\n".join(mod.build_rls_upgrade_sql())
    down_sql = "\n".join(mod.build_rls_downgrade_sql())

    for tbl in ("products", "customers", "transactions", "khata_entries", "draft_bills", "inventory"):
        assert f'ENABLE ROW LEVEL SECURITY' in up_sql
        assert f'ALTER TABLE "{tbl}" FORCE ROW LEVEL SECURITY;' in up_sql
        assert f'CREATE POLICY sarthi_tenant_isolation ON "{tbl}"' in up_sql
        assert f'DISABLE ROW LEVEL SECURITY' in down_sql

    for auth_tbl in ("stores", "users", "owner_stores", "rate_limit_entries"):
        assert f'"{auth_tbl}"' not in up_sql


def test_after_begin_hook_sets_pg_config_on_postgresql_dialect_only():
    app_obj = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "ENABLE_PG_RLS": True,
        }
    )

    pg_conn = MagicMock()
    pg_conn.dialect = SimpleNamespace(name="postgresql")

    sqlite_conn = MagicMock()
    sqlite_conn.dialect = SimpleNamespace(name="sqlite")

    with app_obj.app_context():
        # Without store context -> nothing executed
        _apply_pg_rls_on_after_begin(None, None, pg_conn)
        assert pg_conn.execute.call_count == 0

        # Inside rls_store_context -> Postgres receives set_config(..., true); SQLite skips
        with rls_store_context(42):
            _apply_pg_rls_on_after_begin(None, None, sqlite_conn)
            assert sqlite_conn.execute.call_count == 0

            _apply_pg_rls_on_after_begin(None, None, pg_conn)
            assert pg_conn.execute.call_count == 1
            sql_text, params = pg_conn.execute.call_args[0]
            assert "set_config('app.current_store_id'" in str(sql_text)
            assert params == {"sid": "42"}


_PG_URL = os.environ.get("POSTGRES_TEST_URL")


@pytest.mark.skipif(not _PG_URL, reason="POSTGRES_TEST_URL not configured in local environment")
def test_live_postgres_rls_enforced_for_nosuperuser_app_role():
    app_obj = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": _PG_URL,
            "ENABLE_PG_RLS": True,
            "SKIP_AUTO_CREATE_ALL": True,
            "SEED_DEMO": False,
        }
    )
    with app_obj.app_context():
        role_row = db.session.execute(
            text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
        ).fetchone()
        assert role_row is not None
        assert role_row[0] is False, "CI app role must be NOSUPERUSER"
        assert role_row[1] is False, "CI app role must be NOBYPASSRLS"

    c1 = app_obj.test_client()
    c2 = app_obj.test_client()

    r1 = c1.post(
        "/api/v1/auth/register_owner",
        json={"store_name": "PG Store 1", "name": "O1", "phone": "9011111111", "password": "pass"},
    )
    assert r1.status_code == 201
    s1_id = r1.get_json()["store"]["store_id"]
    p1 = c1.post(
        "/api/v1/products",
        json={"name": "PG Salt 1kg", "unit": "kg", "price": "25.00", "quantity_on_hand": "10"},
    )
    assert p1.status_code == 201

    r2 = c2.post(
        "/api/v1/auth/register_owner",
        json={"store_name": "PG Store 2", "name": "O2", "phone": "9022222222", "password": "pass"},
    )
    assert r2.status_code == 201
    s2_id = r2.get_json()["store"]["store_id"]
    p2 = c2.post(
        "/api/v1/products",
        json={"name": "PG Oil 1L", "unit": "litre", "price": "150.00", "quantity_on_hand": "5"},
    )
    assert p2.status_code == 201

    with app_obj.app_context():
        # Direct SQL WITHOUT setting app.current_store_id returns 0 rows
        unscoped_count = db.session.execute(text("SELECT count(*) FROM products")).scalar()
        assert unscoped_count == 0

        # With app.current_store_id = s1_id, queries see ONLY Store 1 rows even without WHERE
        with rls_store_context(s1_id):
            rows = db.session.execute(text("SELECT store_id, name FROM products")).fetchall()
            assert len(rows) >= 1
            assert all(r[0] == s1_id for r in rows)

            # WITH CHECK prevents inserting a Store 2 row under Store 1 context
            with pytest.raises(Exception):
                db.session.execute(
                    text(
                        "INSERT INTO products (store_id, name, normalized_name, unit, price, is_active, created_at, updated_at) "
                        "VALUES (:sid, 'Hack', 'hack', 'kg', 10.00, true, now(), now())"
                    ),
                    {"sid": s2_id},
                )
            db.session.rollback()
