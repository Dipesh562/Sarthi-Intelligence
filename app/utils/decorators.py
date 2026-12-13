from functools import wraps
from flask import jsonify, session, abort, g
from flask_login import current_user


def require_role(*allowed_roles):
    """
    Decorator to restrict route access to specific roles ('owner', 'helper').
    Returns 401 UNAUTHORIZED if not authenticated, or 403 FORBIDDEN_ROLE if role is not allowed.
    """
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if not current_user.is_authenticated:
                return jsonify({
                    "error": {
                        "code": "UNAUTHORIZED",
                        "message": "Authentication required."
                    }
                }), 401
            
            if current_user.role not in allowed_roles:
                return jsonify({
                    "error": {
                        "code": "FORBIDDEN_ROLE",
                        "message": f"User role '{current_user.role}' does not have permission to access this resource."
                    }
                }), 403

            store_id = get_active_store_id()
            g.current_store_id = store_id
            g.current_user_role = current_user.role
            return fn(*args, **kwargs)
        return wrapper
    return decorator


def get_active_store_id() -> int:
    """
    Returns the active store_id resolved from server auth context (never client input).

    Resolution order:
      1. If session['active_store_id'] is set AND belongs to current_user's active accessible stores -> use it.
      2. Otherwise fall back to first active accessible store (or abort 403 if none active).
    """
    if not current_user.is_authenticated:
        return abort(401)

    accessible = current_user.accessible_store_ids
    requested_id = session.get('active_store_id')
    if requested_id is not None and requested_id in accessible:
        return requested_id

    if requested_id is not None:
        session.pop('active_store_id', None)

    if accessible:
        if current_user.store_id in accessible:
            return current_user.store_id
        return accessible[0]

    return current_user.store_id
