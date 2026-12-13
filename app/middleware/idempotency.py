from __future__ import annotations

import functools
import hashlib
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Tuple

from flask import Response, g, jsonify, make_response, request
from sqlalchemy.exc import IntegrityError, OperationalError

from app.extensions import db
from app.models import IdempotencyKey
from app.utils.decimal_math import decimal_json_dumps
from app.utils.decorators import get_active_store_id

logger = logging.getLogger(__name__)

DEFAULT_TTL_HOURS = 24


def compute_request_hash(method: str, path: str, payload: Any) -> str:
    """Compute a deterministic SHA-256 hash of the endpoint + normalized request body."""
    if isinstance(payload, dict):
        sanitized = {k: v for k, v in payload.items() if k != "idempotency_key"}
    else:
        sanitized = payload
    canonical = decimal_json_dumps(
        {"method": method.upper(), "path": path, "body": sanitized},
        sort_keys=True,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _extract_idempotency_key() -> str:
    header_key = (request.headers.get("X-Idempotency-Key") or "").strip()
    if header_key:
        return header_key
    body = request.get_json(silent=True) or {}
    body_key = str(body.get("idempotency_key") or "").strip()
    if body_key:
        logger.debug(
            "Deprecated body idempotency_key on %s; prefer X-Idempotency-Key header.",
            request.path,
        )
    return body_key


def _commit_with_sqlite_retry(attempts: int = 8) -> None:
    for idx in range(attempts):
        try:
            db.session.commit()
            return
        except OperationalError as exc:
            db.session.rollback()
            if "locked" in str(exc).lower() and idx < attempts - 1:
                time.sleep(0.025 * (idx + 1))
                continue
            raise


def _replay_or_conflict(row: IdempotencyKey, endpoint: str, req_hash: str) -> Tuple[Response, int]:
    if row.request_hash != req_hash or row.endpoint != endpoint:
        return (
            jsonify(
                {
                    "error": {
                        "code": "IDEMPOTENCY_CONFLICT",
                        "message": "Idempotency key already used with a different request payload.",
                    }
                }
            ),
            409,
        )
    resp = make_response(row.response_body, row.response_status)
    resp.mimetype = "application/json"
    resp.headers["X-Idempotency-Replay"] = "true"
    return resp, row.response_status


def require_idempotency_key(fn: Callable[..., Any]) -> Callable[..., Any]:
    """
    Enforces atomic DB-backed idempotency using `idempotency_keys`.
    Must be stacked BELOW @login_required / @tenant_required so auth runs first.
    """

    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any):
        key = _extract_idempotency_key()
        if not key:
            return (
                jsonify(
                    {
                        "error": {
                            "code": "VALIDATION_ERROR",
                            "message": "X-Idempotency-Key header (or idempotency_key) is required.",
                        }
                    }
                ),
                400,
            )
        if len(key) > 128:
            return (
                jsonify(
                    {
                        "error": {
                            "code": "VALIDATION_ERROR",
                            "message": "X-Idempotency-Key must be at most 128 characters.",
                        }
                    }
                ),
                400,
            )

        store_id = get_active_store_id()
        endpoint = request.path
        payload = request.get_json(silent=True) or {}
        req_hash = compute_request_hash(request.method, endpoint, payload)
        now = datetime.now(timezone.utc)

        # Fast-path check for an existing non-expired record
        existing = IdempotencyKey.query.filter_by(store_id=store_id, idempotency_key=key).first()
        if existing:
            exp = existing.expires_at
            if exp and exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            if exp and exp < now:
                IdempotencyKey.query.filter_by(id=existing.id).delete()
                _commit_with_sqlite_retry()
                existing = None

        if existing and existing.response_status != 0:
            return _replay_or_conflict(existing, endpoint, req_hash)

        reservation_id = None
        if existing is None:
            for attempt in range(8):
                reservation = IdempotencyKey(
                    store_id=store_id,
                    idempotency_key=key,
                    endpoint=endpoint,
                    request_hash=req_hash,
                    response_status=0,
                    response_body="{}",
                    created_at=now,
                    expires_at=now + timedelta(hours=DEFAULT_TTL_HOURS),
                )
                try:
                    db.session.add(reservation)
                    db.session.commit()
                    reservation_id = reservation.id
                    break
                except IntegrityError:
                    db.session.rollback()
                    reservation_id = None
                    break
                except OperationalError as exc:
                    db.session.rollback()
                    if "locked" in str(exc).lower() and attempt < 7:
                        time.sleep(0.025 * (attempt + 1))
                        continue
                    raise

        if reservation_id is None:
            # Another concurrent request won the reservation race; poll briefly for completion.
            for _ in range(40):
                db.session.expire_all()
                peer = IdempotencyKey.query.filter_by(
                    store_id=store_id, idempotency_key=key
                ).first()
                if peer and peer.response_status != 0:
                    return _replay_or_conflict(peer, endpoint, req_hash)
                time.sleep(0.025)
            return (
                jsonify(
                    {
                        "error": {
                            "code": "IDEMPOTENCY_IN_PROGRESS",
                            "message": "A request with this idempotency key is currently in progress.",
                        }
                    }
                ),
                409,
            )

        g.active_idempotency_key = key
        g.active_idempotency_record_id = reservation_id
        try:
            raw_result = fn(*args, **kwargs)
            resp = make_response(raw_result)
            status_code = int(resp.status_code)

            if 200 <= status_code < 300:
                body_text = resp.get_data(as_text=True)
                for attempt in range(8):
                    try:
                        rec = db.session.get(IdempotencyKey, reservation_id)
                        if rec:
                            rec.response_status = status_code
                            rec.response_body = body_text
                            db.session.commit()
                        break
                    except OperationalError as exc:
                        db.session.rollback()
                        if "locked" in str(exc).lower() and attempt < 7:
                            time.sleep(0.025 * (attempt + 1))
                            continue
                        raise
            else:
                # Release reservation on 4xx/5xx so transient validation/stock errors can retry
                db.session.rollback()
                IdempotencyKey.query.filter_by(id=reservation_id, response_status=0).delete()
                _commit_with_sqlite_retry()

            return resp
        except Exception:
            db.session.rollback()
            try:
                IdempotencyKey.query.filter_by(id=reservation_id, response_status=0).delete()
                _commit_with_sqlite_retry()
            except Exception:
                db.session.rollback()
            raise
        finally:
            if hasattr(g, "active_idempotency_key"):
                delattr(g, "active_idempotency_key")
            if hasattr(g, "active_idempotency_record_id"):
                delattr(g, "active_idempotency_record_id")

    return wrapper


def optional_idempotency_key(fn: Callable[..., Any]) -> Callable[..., Any]:
    """Enforces idempotency when X-Idempotency-Key is supplied; passes through otherwise."""
    guarded = require_idempotency_key(fn)

    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any):
        if _extract_idempotency_key():
            return guarded(*args, **kwargs)
        return fn(*args, **kwargs)

    return wrapper
