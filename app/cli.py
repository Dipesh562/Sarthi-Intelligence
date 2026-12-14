from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, Optional

import click
from flask import Flask
from flask.cli import AppGroup
from sqlalchemy import or_

from app.extensions import db
from app.middleware.tenant_auth import rls_store_context
from app.models import ChatActionLog, ChatTurn, DraftBill, DraftBillUndoLog, IdempotencyKey, RateLimitEntry, Store, VoiceSession
from app.services.forecast_engine import compute_store_forecasts, evaluate_past_forecasts
from app.services.state_engine import IST_TZ, compute_daily_state_for_store
from app.utils.db_locks import LOCK_CLEANUP_EXPIRED, LOCK_DAILY_STATE, LOCK_PII_REDACT, pg_advisory_lock

_PHONE_PII_RE = re.compile(r"(?:\+?91[\s\-]?)?[6-9]\d{9}\b")


def _mask_phone_pii(text: Optional[str]) -> Optional[str]:
    if not text:
        return text
    return _PHONE_PII_RE.sub("[PHONE_REDACTED]", text)


def redact_old_pii(cutoff_days: int = 30, now: Optional[datetime] = None) -> Dict[str, int]:
    """
    Phase 8 / P8-4 Privacy Job:
    Masks phone numbers older than `cutoff_days` in ChatTurn, ChatActionLog, and VoiceSession
    while keeping Customers, Transactions, KhataEntries, and InventoryMovements completely untouched.
    """
    curr = now or datetime.now(timezone.utc)
    if curr.tzinfo is None:
        curr = curr.replace(tzinfo=timezone.utc)
    cutoff_naive = (curr - timedelta(days=max(1, int(cutoff_days)))).replace(tzinfo=None)

    vs_updated = 0
    for vs in VoiceSession.query.filter(VoiceSession.created_at < cutoff_naive).all():
        masked = _mask_phone_pii(vs.transcript)
        if masked != vs.transcript:
            vs.transcript = masked
            vs_updated += 1

    ct_updated = 0
    for ct in ChatTurn.query.filter(ChatTurn.created_at < cutoff_naive).all():
        m_user = _mask_phone_pii(ct.user_message)
        m_bot = _mask_phone_pii(ct.bot_reply)
        if m_user != ct.user_message or m_bot != ct.bot_reply:
            ct.user_message = m_user
            ct.bot_reply = m_bot
            ct_updated += 1

    ca_updated = 0
    for ca in ChatActionLog.query.filter(ChatActionLog.created_at < cutoff_naive).all():
        m_p = _mask_phone_pii(ca.params_json)
        m_r = _mask_phone_pii(ca.result_json)
        if m_p != ca.params_json or m_r != ca.result_json:
            ca.params_json = m_p
            ca.result_json = m_r
            ca_updated += 1

    db.session.commit()
    return {
        "cutoff_days": int(cutoff_days),
        "voice_sessions_redacted": vs_updated,
        "chat_turns_redacted": ct_updated,
        "chat_action_logs_redacted": ca_updated,
    }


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


def run_daily_state_all_stores(target_date: Optional[date] = None) -> Dict[str, object]:
    """Computes daily SKU state snapshots for all active stores under Postgres advisory lock."""
    with pg_advisory_lock(LOCK_DAILY_STATE) as acquired:
        if not acquired:
            return {"skipped": True, "reason": "advisory_lock_held", "stores_processed": 0}

        snap_date = target_date or (datetime.now(IST_TZ).date() - timedelta(days=1))
        store_ids = [r[0] for r in db.session.query(Store.store_id).filter_by(is_active=True).all()]
        total_skus = 0
        total_forecasts = 0
        total_evaluated = 0
        for sid in store_ids:
            with rls_store_context(sid):
                res = compute_daily_state_for_store(sid, target_date=snap_date)
                total_skus += int(res.get("sku_count", 0))
                fc_res = compute_store_forecasts(
                    sid,
                    as_of_date=snap_date,
                    persist_states=True,
                    log_horizon=True,
                )
                total_forecasts += len(fc_res.get("items", []))
                eval_res = evaluate_past_forecasts(sid, as_of_date=snap_date)
                total_evaluated += int(eval_res.get("evaluated_count", 0))

        return {
            "skipped": False,
            "snapshot_date": snap_date.isoformat(),
            "stores_processed": len(store_ids),
            "skus_snapshotted": total_skus,
            "forecasts_computed": total_forecasts,
            "forecasts_evaluated": total_evaluated,
        }


jobs_cli = AppGroup("jobs", help="Background maintenance and cleanup jobs.")


@jobs_cli.command("cleanup-expired")
def cleanup_expired_command() -> None:
    """Purge inactive drafts (updated_at > 24h) and expired idempotency keys."""
    with pg_advisory_lock(LOCK_CLEANUP_EXPIRED) as acquired:
        if not acquired:
            click.echo("Cleanup skipped: advisory lock held by another worker.")
            return
        summary = cleanup_expired_records()
        click.echo(
            f"Cleanup complete: drafts={summary['deleted_drafts']}, "
            f"idempotency_keys={summary['deleted_idempotency_keys']}, "
            f"rate_limits={summary['deleted_rate_limits']}"
        )


@jobs_cli.command("run-daily-state")
@click.option("--date", "date_str", default=None, help="Target IST date YYYY-MM-DD (defaults to yesterday IST).")
def run_daily_state_command(date_str: Optional[str]) -> None:
    """Compute daily SKU state snapshots (`daily_sku_states`) across all active stores."""
    target = date.fromisoformat(date_str) if date_str else None
    summary = run_daily_state_all_stores(target_date=target)
    if summary.get("skipped"):
        click.echo("Daily state job skipped: advisory lock held by another worker.")
        return
    click.echo(
        f"Daily state complete: date={summary['snapshot_date']}, "
        f"stores={summary['stores_processed']}, skus={summary['skus_snapshotted']}"
    )


@jobs_cli.command("redact-old-pii")
@click.option("--days", default=30, type=int, help="Mask PII in chat/voice logs older than N days (default 30).")
def redact_old_pii_command(days: int) -> None:
    """Mask phone numbers older than N days in VoiceSession, ChatTurn, and ChatActionLog."""
    with pg_advisory_lock(LOCK_PII_REDACT) as acquired:
        if not acquired:
            click.echo("PII redaction skipped: advisory lock held by another worker.")
            return
        summary = redact_old_pii(cutoff_days=days)
        click.echo(
            f"PII redaction complete (>{summary['cutoff_days']}d): "
            f"voice={summary['voice_sessions_redacted']}, "
            f"turns={summary['chat_turns_redacted']}, "
            f"actions={summary['chat_action_logs_redacted']}"
        )


def register_cli(app_obj: Flask) -> None:
    app_obj.cli.add_command(jobs_cli)
