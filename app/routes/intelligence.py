from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any
from flask import Blueprint, request
from flask_login import current_user

from app.middleware.idempotency import require_idempotency_key
from app.services.forecast_engine import compute_store_forecasts
from app.services.state_engine import IST_TZ, compute_daily_state_for_store, get_store_data_maturity
from app.utils.decorators import get_active_store_id, require_role
from app.utils.envelope import api_error, api_success

intelligence_bp = Blueprint('intelligence', __name__, url_prefix='/api/v1/intelligence')


def _serialize_decimals(obj: Any) -> Any:
    if isinstance(obj, Decimal):
        return str(obj)
    if isinstance(obj, dict):
        return {k: _serialize_decimals(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_serialize_decimals(v) for v in obj]
    return obj


@intelligence_bp.route('/data-maturity', methods=['GET'])
@require_role('owner')
def get_data_maturity():
    """
    GET /api/v1/intelligence/data-maturity (Phase 3 / P3-3, C6)
    OWNER-only canonical Data Maturity tier and DCS score.
    """
    store_id = get_active_store_id()
    maturity = get_store_data_maturity(store_id)
    return api_success(maturity, status_code=200)


@intelligence_bp.route('/state/refresh', methods=['POST'])
@require_role('owner')
@require_idempotency_key
def refresh_daily_state():
    """
    POST /api/v1/intelligence/state/refresh (Phase 3 / P3-2)
    OWNER-only synchronous snapshot refresh for today & yesterday (or specified snapshot_date).
    """
    data = request.get_json(silent=True) or {}
    store_id = get_active_store_id()
    raw_date = data.get('snapshot_date')

    if raw_date:
        try:
            target = date.fromisoformat(str(raw_date))
        except ValueError:
            return api_error('VALIDATION_ERROR', 'snapshot_date must be YYYY-MM-DD.', status_code=422)
        res = compute_daily_state_for_store(store_id, target_date=target)
        compute_store_forecasts(store_id, as_of_date=target, persist_states=True, log_horizon=True)
        return api_success({"refreshed": [res]}, status_code=200)

    today_ist = datetime.now(IST_TZ).date()
    yesterday_ist = today_ist - timedelta(days=1)
    r_yest = compute_daily_state_for_store(store_id, target_date=yesterday_ist)
    compute_store_forecasts(store_id, as_of_date=yesterday_ist, persist_states=True, log_horizon=True)
    r_today = compute_daily_state_for_store(store_id, target_date=today_ist)
    compute_store_forecasts(store_id, as_of_date=today_ist, persist_states=True, log_horizon=True)
    return api_success({"refreshed": [r_yest, r_today]}, status_code=200)


@intelligence_bp.route('/forecasts', methods=['GET'])
@require_role('owner')
def get_store_forecasts():
    """
    GET /api/v1/intelligence/forecasts (Phase 4 / P4-3)
    OWNER-only demand velocity, days-until-stockout, and C9 accuracy summary.
    Supports `?filter=critical|all&page=1&per_page=50`.
    """
    store_id = get_active_store_id()
    filter_mode = (request.args.get('filter') or 'all').strip().lower()
    if filter_mode not in {'all', 'critical'}:
        return api_error('VALIDATION_ERROR', "filter must be 'all' or 'critical'.", status_code=422)

    page = max(1, request.args.get('page', default=1, type=int) or 1)
    per_page = min(100, max(1, request.args.get('per_page', default=50, type=int) or 50))

    raw_date = request.args.get('as_of_date')
    as_of: date | None = None
    if raw_date:
        try:
            as_of = date.fromisoformat(str(raw_date))
        except ValueError:
            return api_error('VALIDATION_ERROR', 'as_of_date must be YYYY-MM-DD.', status_code=422)

    result = compute_store_forecasts(store_id, as_of_date=as_of, persist_states=False, log_horizon=False)
    items = result['items']
    if filter_mode == 'critical':
        items = [it for it in items if it.get('stockout_risk') in {'CRITICAL_STOCKOUT_RISK', 'LOW_COVER'}]

    total_items = len(items)
    start = (page - 1) * per_page
    paged_items = items[start:start + per_page]

    payload = {
        'data_maturity': result['data_maturity'],
        'items': paged_items,
        'accuracy_summary': result['accuracy_summary'],
        'pagination': {
            'page': page,
            'per_page': per_page,
            'total_items': total_items,
            'filter': filter_mode,
        },
    }
    return api_success(_serialize_decimals(payload), status_code=200)
