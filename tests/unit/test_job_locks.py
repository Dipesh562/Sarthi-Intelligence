from __future__ import annotations

from datetime import date
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest

from app import create_app
from app.cli import run_daily_state_all_stores
from app.extensions import db
from app.models import DailySKUState, Inventory, Product, Store
from app.utils.db_locks import pg_advisory_lock


@pytest.fixture
def app():
    app_obj = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    with app_obj.app_context():
        db.create_all()
        yield app_obj
        db.session.remove()
        db.drop_all()


def test_flask_jobs_run_daily_state_cli_and_sqlite_lock(app):
    store = Store(name="Job Store", is_active=True)
    db.session.add(store)
    db.session.flush()
    p = Product(store_id=store.store_id, name="Tea 250g", normalized_name="tea 250g", unit="packet", price=Decimal("140.00"))
    db.session.add(p)
    db.session.flush()
    db.session.add(Inventory(product_id=p.product_id, quantity_on_hand=Decimal("8.000"), low_stock_threshold=Decimal("2.000")))
    db.session.commit()

    runner = app.test_cli_runner()
    res = runner.invoke(args=["jobs", "run-daily-state", "--date", "2026-12-10"])
    assert res.exit_code == 0
    assert "Daily state complete" in res.output
    assert DailySKUState.query.filter_by(store_id=store.store_id, snapshot_date=date(2026, 12, 10)).count() == 1


def test_postgres_advisory_lock_skips_second_worker_and_unlocks_when_acquired(app):
    # Simulate PostgreSQL engine where lock is already held -> pg_try_advisory_lock returns False
    mock_conn_held = MagicMock()
    mock_conn_held.execute.return_value.scalar.return_value = False
    mock_engine_held = MagicMock()
    mock_engine_held.dialect.name = "postgresql"
    mock_engine_held.connect.return_value = mock_conn_held

    with patch("app.utils.db_locks.db") as mock_db:
        mock_db.engine = mock_engine_held
        summary = run_daily_state_all_stores(target_date=date(2026, 12, 10))
        assert summary["skipped"] is True
        assert summary["reason"] == "advisory_lock_held"
        assert summary["stores_processed"] == 0
        # Unlock must NOT be called when lock wasn't acquired
        assert mock_conn_held.execute.call_count == 1

    # Simulate PostgreSQL engine where lock IS acquired -> executes & unlocks cleanly
    mock_conn_ok = MagicMock()
    mock_conn_ok.execute.return_value.scalar.return_value = True
    mock_engine_ok = MagicMock()
    mock_engine_ok.dialect.name = "postgresql"
    mock_engine_ok.connect.return_value = mock_conn_ok

    with patch("app.utils.db_locks.db") as mock_db:
        mock_db.engine = mock_engine_ok
        with pg_advisory_lock(900101) as acquired:
            assert acquired is True
        sql_calls = [str(c.args[0]) for c in mock_conn_ok.execute.call_args_list]
        assert any("pg_try_advisory_lock" in s for s in sql_calls)
        assert any("pg_advisory_unlock" in s for s in sql_calls)
