from __future__ import annotations

import contextlib
import contextvars
import functools
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Iterator, Optional, Tuple

from flask import current_app, g, has_app_context, has_request_context, jsonify, make_response, request, session
from flask_login import current_user
from sqlalchemy import event, text
from sqlalchemy.orm import Session

from app.extensions import db
from app.models import RateLimitEntry, Store
from app.utils.decorators import get_active_store_id

_rls_store_override: contextvars.ContextVar[Optional[int]] = contextvars.ContextVar(
    "sarthi_rls_store_override", default=None
)
_rls_listener_registered = False

LOGIN_MINUTE_LIMIT = 5
LOGIN_HOUR_LIMIT = 20
CSRF_EXEMPT_PATHS = frozenset(
    {
        "/api/v1/auth/login",
        "/api/v1/auth/register_owner",
        "/health",
    }
)


def _utc_now_for_db() -> datetime:
    now = datetime.now(timezone.utc)
    if db.engine.dialect.name == "sqlite":
        return now.replace(tzinfo=None)
    return now


def _normalize_dt(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if db.engine.dialect.name == "sqlite" and dt.tzinfo is not None:
        return dt.replace(tzinfo=None)
    if db.engine.dialect.name != "sqlite" and dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def ensure_csrf_token() -> str:
    tok = session.get("csrf_token")
    if not tok:
        tok = secrets.token_urlsafe(32)
        session["csrf_token"] = tok
    return tok


def check_login_rate_limit(phone: str, remote_addr: str) -> Optional[Tuple[Any, int]]:
    """
    Check DB-backed sliding window limits for failed logins (5/min, 20/hr).
    Returns a (response, 429) tuple if blocked, or None if allowed.
    """
    now = _utc_now_for_db()
    clean_phone = (phone or "").strip()
    clean_ip = (remote_addr or "unknown").strip()

    for suffix, window_sec, max_attempts in (
        ("min", 60, LOGIN_MINUTE_LIMIT),
        ("hr", 3600, LOGIN_HOUR_LIMIT),
    ):
        bucket_key = f"login_{suffix}:{clean_ip}:{clean_phone}"
        entry = RateLimitEntry.query.filter_by(bucket_key=bucket_key).first()
        if not entry:
            continue
        locked_until = _normalize_dt(entry.locked_until)
        window_start = _normalize_dt(entry.window_start)
        if locked_until and locked_until > now:
            retry_after = max(1, int((locked_until - now).total_seconds()))
            resp = make_response(
                jsonify(
                    {
                        "error": {
                            "code": "RATE_LIMIT_EXCEEDED",
                            "message": "Too many failed login attempts. Please try again later.",
                        }
                    }
                ),
                429,
            )
            resp.headers["Retry-After"] = str(retry_after)
            return resp, 429
        if window_start and (now - window_start).total_seconds() <= window_sec and entry.attempt_count >= max_attempts:
            resp = make_response(
                jsonify(
                    {
                        "error": {
                            "code": "RATE_LIMIT_EXCEEDED",
                            "message": "Too many failed login attempts. Please try again later.",
                        }
                    }
                ),
                429,
            )
            resp.headers["Retry-After"] = str(window_sec)
            return resp, 429
    return None


def record_login_failure(phone: str, remote_addr: str) -> None:
    now = _utc_now_for_db()
    clean_phone = (phone or "").strip()
    clean_ip = (remote_addr or "unknown").strip()

    for suffix, window_sec, max_attempts, lock_sec in (
        ("min", 60, LOGIN_MINUTE_LIMIT, 60),
        ("hr", 3600, LOGIN_HOUR_LIMIT, 3600),
    ):
        bucket_key = f"login_{suffix}:{clean_ip}:{clean_phone}"
        entry = RateLimitEntry.query.filter_by(bucket_key=bucket_key).first()
        if not entry:
            entry = RateLimitEntry(
                bucket_key=bucket_key,
                window_start=now,
                attempt_count=1,
                locked_until=None,
                updated_at=now,
            )
            db.session.add(entry)
        else:
            window_start = _normalize_dt(entry.window_start)
            if not window_start or (now - window_start).total_seconds() > window_sec:
                entry.window_start = now
                entry.attempt_count = 1
                entry.locked_until = None
            else:
                entry.attempt_count += 1
                if entry.attempt_count >= max_attempts:
                    entry.locked_until = now + timedelta(seconds=lock_sec)
            entry.updated_at = now
    db.session.commit()


def clear_login_failures(phone: str, remote_addr: str) -> None:
    clean_phone = (phone or "").strip()
    clean_ip = (remote_addr or "unknown").strip()
    keys = [f"login_min:{clean_ip}:{clean_phone}", f"login_hr:{clean_ip}:{clean_phone}"]
    RateLimitEntry.query.filter(RateLimitEntry.bucket_key.in_(keys)).delete(
        synchronize_session=False
    )
    db.session.commit()


def tenant_required(fn_or_role: Any = None, *more_roles: str, roles: Tuple[str, ...] = ("owner", "helper")):
    """
    Enforces authenticated session, active store membership (sets g.current_store_id),
    and RBAC role check (sets g.current_user_role).
    Supports @tenant_required, @tenant_required('owner'), and @tenant_required(roles=('owner',)).
    """
    if callable(fn_or_role):
        allowed = roles
        target_fn = fn_or_role
        return _build_tenant_wrapper(target_fn, allowed)

    if isinstance(fn_or_role, str):
        allowed = (fn_or_role, *more_roles)
    else:
        allowed = roles

    def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        return _build_tenant_wrapper(fn, allowed)

    return decorator


def _build_tenant_wrapper(fn: Callable[..., Any], allowed_roles: Tuple[str, ...]) -> Callable[..., Any]:
    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any):
        if not current_user.is_authenticated:
            return (
                jsonify(
                    {
                        "error": {
                            "code": "UNAUTHORIZED",
                            "message": "Authentication required.",
                        }
                    }
                ),
                401,
            )

        if current_user.role not in allowed_roles:
            return (
                jsonify(
                    {
                        "error": {
                            "code": "FORBIDDEN_ROLE",
                            "message": f"User role '{current_user.role}' does not have permission to access this resource.",
                        }
                    }
                ),
                403,
            )

        active_store_ids = current_user.accessible_store_ids
        if not active_store_ids:
            return (
                jsonify(
                    {
                        "error": {
                            "code": "STORE_INACTIVE",
                            "message": "No active store found for your account.",
                        }
                    }
                ),
                403,
            )

        store_id = get_active_store_id()
        store = db.session.get(Store, store_id)
        if not store or not store.is_active:
            return (
                jsonify(
                    {
                        "error": {
                            "code": "STORE_INACTIVE",
                            "message": "Store is deactivated.",
                        }
                    }
                ),
                403,
            )

        g.current_store_id = store_id
        g.current_user_role = current_user.role
        return fn(*args, **kwargs)

    return wrapper


@contextlib.contextmanager
def rls_store_context(store_id: Optional[int]) -> Iterator[None]:
    """Bind an explicit tenant store_id for background jobs/CLI running with Postgres RLS."""
    token = _rls_store_override.set(store_id)
    try:
        if (
            store_id is not None
            and has_app_context()
            and current_app.config.get("ENABLE_PG_RLS")
            and db.engine.dialect.name == "postgresql"
        ):
            db.session.execute(
                text("SELECT set_config('app.current_store_id', :sid, true)"),
                {"sid": str(store_id)},
            )
        yield
    finally:
        _rls_store_override.reset(token)


def resolve_rls_store_id() -> Optional[int]:
    """Return active tenant store_id from explicit background override or HTTP request context."""
    override = _rls_store_override.get()
    if override is not None:
        return override
    if has_request_context():
        sid = getattr(g, "current_store_id", None)
        if sid is not None:
            return sid
    return None


def _apply_pg_rls_on_after_begin(session_obj: Any, transaction: Any, connection: Any) -> None:
    if not has_app_context() or not current_app.config.get("ENABLE_PG_RLS"):
        return
    if connection.dialect.name != "postgresql":
        return
    sid = resolve_rls_store_id()
    if sid is not None:
        connection.execute(
            text("SELECT set_config('app.current_store_id', :sid, true)"),
            {"sid": str(sid)},
        )


def register_pg_rls_listener() -> None:
    global _rls_listener_registered
    if not _rls_listener_registered:
        event.listen(Session, "after_begin", _apply_pg_rls_on_after_begin)
        _rls_listener_registered = True


def init_tenant_context_hooks(app_obj) -> None:
    """Register request-level tenant context population, Postgres RLS after_begin hook, and optional CSRF."""
    register_pg_rls_listener()

    @app_obj.before_request
    def _populate_tenant_and_check_csrf():
        if current_user.is_authenticated:
            accessible = current_user.accessible_store_ids
            if not accessible and request.path.startswith("/api/"):
                if request.path not in ("/api/v1/auth/logout", "/api/v1/auth/csrf"):
                    return (
                        jsonify(
                            {
                                "error": {
                                    "code": "STORE_INACTIVE",
                                    "message": "No active store found for your account.",
                                }
                            }
                        ),
                        403,
                    )
            elif accessible:
                g.current_store_id = get_active_store_id()
                g.current_user_role = current_user.role
            else:
                g.current_store_id = current_user.store_id
                g.current_user_role = current_user.role

            if (
                current_app.config.get("ENABLE_PG_RLS")
                and getattr(g, "current_store_id", None) is not None
                and db.engine.dialect.name == "postgresql"
            ):
                # Also set on any transaction already opened during Flask-Login user_loader
                db.session.execute(
                    text("SELECT set_config('app.current_store_id', :sid, true)"),
                    {"sid": str(g.current_store_id)},
                )

        if current_app.config.get("ENABLE_CSRF") and request.method in ("POST", "PUT", "PATCH", "DELETE"):
            if request.path in CSRF_EXEMPT_PATHS:
                return None
            expected = session.get("csrf_token")
            supplied = request.headers.get("X-CSRFToken")
            if not supplied:
                body = request.get_json(silent=True) or {}
                supplied = body.get("_csrf_token") or request.form.get("_csrf_token")
            if not expected or not supplied or not hmac.compare_digest(str(expected), str(supplied)):
                return (
                    jsonify(
                        {
                            "error": {
                                "code": "CSRF_FAILED",
                                "message": "Missing or invalid CSRF token.",
                            }
                        }
                    ),
                    403,
                )
        return None
