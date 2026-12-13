from __future__ import annotations

from typing import Any, Dict, Optional
from flask import g, has_request_context, jsonify


def current_request_id() -> Optional[str]:
    if has_request_context():
        return getattr(g, "request_id", None)
    return None


def api_success(data: Any = None, status_code: int = 200):
    payload: Dict[str, Any] = {
        "success": True,
        "data": data,
        "error": None,
        "meta": {"request_id": current_request_id()},
    }
    return jsonify(payload), status_code


def api_error(code: str, message: str, status_code: int = 400, details: Any = None):
    err: Dict[str, Any] = {"code": code, "message": message}
    if details is not None:
        err["details"] = details
    payload: Dict[str, Any] = {
        "success": False,
        "data": None,
        "error": err,
        "meta": {"request_id": current_request_id()},
    }
    return jsonify(payload), status_code
