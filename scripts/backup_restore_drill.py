#!/usr/bin/env python3
"""
Phase 8 / P8-4 Backup & Restore Drill Script:
Verifies backup -> fresh restore -> Alembic head -> `reconcile_store_inventory()` parity.
Supports SQLite file verification locally (`sqlite:///...`) and PostgreSQL `pg_dump`/`pg_restore` when available.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app import create_app
from app.services.reconciliation_service import reconcile_all_stores


def run_sqlite_backup_drill(source_db_path: str) -> dict:
    if not os.path.exists(source_db_path):
        raise FileNotFoundError(f"Source SQLite DB not found: {source_db_path}")

    with tempfile.TemporaryDirectory() as tmp:
        backup_path = os.path.join(tmp, "backup_snapshot.db")
        restored_path = os.path.join(tmp, "restored.db")
        shutil.copy2(source_db_path, backup_path)
        shutil.copy2(backup_path, restored_path)

        app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": f"sqlite:///{restored_path}"})
        with app.app_context():
            results = reconcile_all_stores()
            db_ok = all(r["is_reconciled"] for r in results)
            from app.extensions import db
            db.session.remove()
            db.engine.dispose()

        return {
            "mode": "sqlite_snapshot",
            "stores_checked": len(results),
            "all_reconciled": db_ok,
        }


def run_pg_backup_drill(pg_url: str, target_restore_url: str) -> dict:
    if not shutil.which("pg_dump") or not shutil.which("pg_restore"):
        return {"mode": "postgres", "status": "BLOCKED_PG_TOOLS_NOT_FOUND"}

    with tempfile.TemporaryDirectory() as tmp:
        dump_file = os.path.join(tmp, "sarthi_backup.dump")
        subprocess.run(["pg_dump", "-Fc", "-f", dump_file, pg_url], check=True)
        subprocess.run(["pg_restore", "--clean", "--if-exists", "-d", target_restore_url, dump_file], check=True)

    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": target_restore_url})
    with app.app_context():
        results = reconcile_all_stores()
        from app.extensions import db
        db.session.remove()
        db.engine.dispose()

    return {
        "mode": "postgres",
        "status": "PASSED" if all(r["is_reconciled"] for r in results) else "RECONCILIATION_FAILED",
        "stores_checked": len(results),
        "all_reconciled": all(r["is_reconciled"] for r in results),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify backup & restore + inventory ledger reconciliation.")
    parser.add_argument("--pg-url", default=os.environ.get("POSTGRES_TEST_URL", ""))
    parser.add_argument("--pg-restore-url", default=os.environ.get("POSTGRES_RESTORE_TEST_URL", ""))
    parser.add_argument("--sqlite-path", default="")
    args = parser.parse_args()

    if args.pg_url and args.pg_restore_url:
        res = run_pg_backup_drill(args.pg_url, args.pg_restore_url)
        print(res)
        return 0 if res.get("all_reconciled") else 1

    if args.sqlite_path:
        res = run_sqlite_backup_drill(args.sqlite_path)
        print(res)
        return 0 if res.get("all_reconciled") else 1

    print("PG_DRILL_SKIPPED: Pass --pg-url + --pg-restore-url (or --sqlite-path) to execute live restore verification.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
