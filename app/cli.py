from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict, Optional

import click
from flask import Flask
from flask.cli import AppGroup
from sqlalchemy import or_

from app.extensions import db
from app.middleware.tenant_auth import rls_store_context
from app.models import DraftBill, DraftBillUndoLog, IdempotencyKey, RateLimitEntry, Store


def cleanup_expired_records(now: Optional[datetime] = None) -> Dict[str, int]:
    """
    Purge expired transient records:
    - draft_bills inactive for >24 hours by `updated_at` (last-activity, C8)
    - idempotency_keys whose `expires_at` has passed
    - rate_limit_entries whose window is >24h old and no active lock
    """
    curr = now or datetime.now(timezone.utc)
    if curr.tzinfo is None:
        curr = curr.replace(tzinfo=timezone.utc)

    cutoff_24h = curr - timedelta(hours=24)
    cutoff_naive = cutoff_24h.replace(tzinfo=None)
    curr_naive = curr.replace(tzinfo=None)

    # Compare safely across naive SQLite datetimes and timezone-aware Postgres datetimes
    draft_cutoff = cutoff_24h if db.engine.dialect.name != "sqlite" else cutoff_naive
    expiry_cutoff = curr if db.engine.dialect.name != "sqlite" else curr_naive

    deleted_drafts = 0
    deleted_idempotency = 0

    store_ids = [r[0] for r in db.session.query(Store.store_id).all()]
    for sid in store_ids:
        with rls_store_context(sid):
            stale_draft_ids = [
                r[0]
                for r in db.session.query(DraftBill.draft_bill_id)
                .filter(DraftBill.store_id == sid, DraftBill.updated_at < draft_cutoff)
                .all()
            ]
            if stale_draft_ids:
                DraftBillUndoLog.query.filter(
                    DraftBillUndoLog.store_id == sid,
                    DraftBillUndoLog.draft_bill_id.in_(stale_draft_ids),
                ).delete(synchronize_session=False)
                deleted_drafts += int(
                    DraftBill.query.filter(
                        DraftBill.store_id == sid,
                        DraftBill.draft_bill_id.in_(stale_draft_ids),
                    ).delete(synchronize_session=False)
                    or 0
                )

            deleted_idempotency += int(
                IdempotencyKey.query.filter(
                    IdempotencyKey.store_id == sid,
                    IdempotencyKey.expires_at < expiry_cutoff,
                ).delete(synchronize_session=False)
                or 0
            )
            db.session.commit()

    deleted_rate_limits = RateLimitEntry.query.filter(
        RateLimitEntry.window_start < draft_cutoff,
        or_(RateLimitEntry.locked_until.is_(None), RateLimitEntry.locked_until < expiry_cutoff),
    ).delete(synchronize_session=False)

    db.session.commit()
    return {
        "deleted_drafts": int(deleted_drafts or 0),
        "deleted_idempotency_keys": int(deleted_idempotency or 0),
        "deleted_rate_limits": int(deleted_rate_limits or 0),
    }


jobs_cli = AppGroup("jobs", help="Background maintenance and cleanup jobs.")


@jobs_cli.command("cleanup-expired")
def cleanup_expired_command() -> None:
    """Purge inactive drafts (updated_at > 24h) and expired idempotency keys."""
    summary = cleanup_expired_records()
    click.echo(
        f"Cleanup complete: drafts={summary['deleted_drafts']}, "
        f"idempotency_keys={summary['deleted_idempotency_keys']}, "
        f"rate_limits={summary['deleted_rate_limits']}"
    )


def register_cli(app_obj: Flask) -> None:
    app_obj.cli.add_command(jobs_cli)
