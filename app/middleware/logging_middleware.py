import json
import logging
import re
import time
import uuid
from datetime import datetime, timezone
from flask import Flask, g, has_request_context, request, session
from flask_login import current_user

_VALID_REQ_ID_RE = re.compile(r"^[A-Za-z0-9._\-]{1,64}$")


class JsonLogFormatter(logging.Formatter):
    """Formats log records as single-line JSON without PII or secret values."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": getattr(record, "request_id", None),
        }
        if has_request_context() and payload["request_id"] is None:
            payload["request_id"] = getattr(g, "request_id", None)

        for field in ("method", "path", "status_code", "latency_ms", "store_id", "user_id"):
            val = getattr(record, field, None)
            if val is not None or field in ("store_id", "user_id") and hasattr(record, field):
                payload[field] = val

        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)

        return json.dumps(payload, ensure_ascii=False)


def configure_logging(app: Flask) -> None:
    """Attaches JsonLogFormatter to root / sarthi loggers when STRUCTURED_LOGGING is enabled."""
    if not app.config.get("STRUCTURED_LOGGING", True):
        return

    root_logger = logging.getLogger()
    if not root_logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(JsonLogFormatter())
        root_logger.addHandler(handler)
    else:
        for handler in root_logger.handlers:
            if isinstance(handler, logging.StreamHandler) and not isinstance(handler.formatter, JsonLogFormatter):
                # Preserve pytest caplog handlers untouched; format stdout stream handlers
                if getattr(handler, "stream", None) is not None and type(handler).__name__ == "StreamHandler":
                    handler.setFormatter(JsonLogFormatter())

    if root_logger.level == logging.NOTSET:
        root_logger.setLevel(logging.INFO)

    http_logger = logging.getLogger("sarthi.http")
    http_logger.setLevel(logging.INFO)
    http_logger.disabled = False
    http_logger.propagate = True


def _resolve_auth_ids() -> tuple[int | None, int | None]:
    user_id = None
    store_id = None
    try:
        if current_user and getattr(current_user, "is_authenticated", False):
            user_id = getattr(current_user, "user_id", None)
            store_id = session.get("active_store_id") or getattr(current_user, "store_id", None)
    except Exception:
        pass
    return store_id, user_id


def init_request_logging(app: Flask) -> None:
    """Registers correlation request_id generation and structured HTTP access logs."""
    http_logger = logging.getLogger("sarthi.http")
    http_logger.disabled = False
    http_logger.propagate = True

    @app.before_request
    def _attach_request_id():
        incoming = request.headers.get("X-Request-ID", "").strip()
        if incoming and _VALID_REQ_ID_RE.match(incoming):
            g.request_id = incoming
        else:
            g.request_id = uuid.uuid4().hex
        g.request_start_time = time.perf_counter()

    @app.after_request
    def _emit_request_log(response):
        req_id = getattr(g, "request_id", None) or uuid.uuid4().hex
        response.headers["X-Request-ID"] = req_id

        if app.config.get("STRUCTURED_LOGGING", True):
            start = getattr(g, "request_start_time", None)
            latency_ms = round((time.perf_counter() - start) * 1000.0, 2) if start is not None else 0.0
            store_id, user_id = _resolve_auth_ids()
            http_logger.info(
                "http_request",
                extra={
                    "request_id": req_id,
                    "method": request.method,
                    "path": request.path,
                    "status_code": response.status_code,
                    "latency_ms": latency_ms,
                    "store_id": store_id,
                    "user_id": user_id,
                },
            )
        return response

