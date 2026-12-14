#!/usr/bin/env python3
"""
Phase 8 / P8-3 Concurrency Load & Soak Test Harness (PostgreSQL Target).
Simulates 20 concurrent store workers executing two-stage Draft -> Confirm billing cycles
and verifies zero 500s, zero deadlocks, p95 billing latency < 500ms, and 100% ledger reconciliation.

Requires live PostgreSQL via `--database-url` or `POSTGRES_TEST_URL`.
Never fabricates latency benchmarks when Postgres is unavailable.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import os
import sys
import time
import uuid
from decimal import Decimal

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app import create_app
from app.extensions import db
from app.models import Inventory, InventoryMovement, Product, User
from app.services.reconciliation_service import reconcile_store_inventory


def run_load_test(db_url: str, workers: int = 20, iterations: int = 3) -> dict:
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": db_url})
    with app.app_context():
        db.create_all()
        client = app.test_client()
        client.post(
            "/api/v1/auth/register_owner",
            json={"store_name": "Load Store", "name": "Owner", "phone": "9900000111", "password": "pass"},
        )
        p = Product(store_id=1, name="Load Test Salt", normalized_name="load test salt", unit="kg", price=Decimal("25.00"), cost_price=Decimal("20.00"))
        db.session.add(p)
        db.session.flush()
        init_q = Decimal("1000.000")
        db.session.add(Inventory(product_id=p.product_id, quantity_on_hand=init_q, low_stock_threshold=Decimal("10.000")))
        db.session.add(InventoryMovement(store_id=1, product_id=p.product_id, movement_type="STOCK_IN", quantity=init_q, previous_stock=Decimal("0.000"), new_stock=init_q, unit_cost_price=Decimal("20.00")))
        db.session.commit()
        pid = p.product_id

    latencies_ms = []
    errors = []

    def _worker_task(worker_idx: int) -> None:
        c = app.test_client()
        c.post("/api/v1/auth/login", json={"phone": "9900000111", "password": "pass"})
        for it in range(iterations):
            t0 = time.perf_counter()
            dr = c.post("/api/v1/billing/create", json={"items": [{"product_id": pid, "quantity": "1.000"}]})
            if dr.status_code != 201:
                errors.append((worker_idx, it, "create", dr.status_code))
                continue
            did = dr.get_json()["draft_bill_id"]
            cf = c.post(
                "/api/v1/billing/confirm",
                json={"draft_bill_id": did, "payment_status": "paid"},
                headers={"X-Idempotency-Key": f"load-{worker_idx}-{it}-{uuid.uuid4().hex[:8]}"},
            )
            dt_ms = (time.perf_counter() - t0) * 1000.0
            latencies_ms.append(dt_ms)
            if cf.status_code >= 500 or cf.status_code not in (200, 201):
                errors.append((worker_idx, it, "confirm", cf.status_code))

    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        list(ex.map(_worker_task, range(workers)))

    latencies_ms.sort()
    p95 = latencies_ms[int(0.95 * (len(latencies_ms) - 1))] if latencies_ms else None
    with app.app_context():
        recon = reconcile_store_inventory(1)

    return {
        "workers": workers,
        "iterations_per_worker": iterations,
        "completed": len(latencies_ms),
        "errors": errors,
        "p95_ms": round(p95, 2) if p95 is not None else None,
        "is_reconciled": recon["is_reconciled"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="20-user Postgres concurrency load & soak test.")
    parser.add_argument("--database-url", default=os.environ.get("POSTGRES_TEST_URL", ""))
    parser.add_argument("--workers", type=int, default=20)
    parser.add_argument("--iterations", type=int, default=3)
    args = parser.parse_args()

    if not args.database_url or not args.database_url.startswith("postgresql"):
        print("POSTGRES_UNAVAILABLE: Set POSTGRES_TEST_URL or pass --database-url postgresql://... to run load test.")
        return 0

    rep = run_load_test(args.database_url, workers=args.workers, iterations=args.iterations)
    print("=== Vyapar Saarthi Load Test Report ===")
    for k, v in rep.items():
        print(f"{k}: {v}")
    return 0 if (not rep["errors"] and rep["is_reconciled"] and (rep["p95_ms"] or 0) < 500) else 1


if __name__ == "__main__":
    raise SystemExit(main())
