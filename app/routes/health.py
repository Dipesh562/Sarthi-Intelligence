from __future__ import annotations

from decimal import Decimal
from flask import Blueprint, jsonify

from app.models import ChatSession, ChatTurn, DemandForecastLog, VoiceSession
from app.services.reconciliation_service import reconcile_store_inventory
from app.utils.decorators import get_active_store_id, require_role
from app.utils.envelope import api_success

health_bp = Blueprint('health', __name__)


@health_bp.route('/health', methods=['GET'])
def health_check():
    return jsonify({
        "status": "healthy",
        "service": "Vyapar Saarthi AI API",
        "version": "1.0.0"
    }), 200


@health_bp.route('/api/v1/health/metrics', methods=['GET'])
@require_role('owner')
def health_metrics():
    """
    GET /api/v1/health/metrics (Phase 8 / P8-4)
    OWNER-only store-scoped operational & AI observability telemetry.
    """
    store_id = get_active_store_id()
    total_voice = VoiceSession.query.filter_by(store_id=store_id).count()
    clarifications = VoiceSession.query.filter_by(store_id=store_id, needed_clarification=True).count()

    session_ids = [s.session_id for s in ChatSession.query.filter_by(store_id=store_id).all()]
    total_turns = 0
    degraded_turns = 0
    if session_ids:
        total_turns = ChatTurn.query.filter(ChatTurn.session_id.in_(session_ids)).count()
        degraded_turns = ChatTurn.query.filter(
            ChatTurn.session_id.in_(session_ids),
            ChatTurn.turn_status == 'degraded',
        ).count()

    evaluated_forecasts = DemandForecastLog.query.filter(
        DemandForecastLog.store_id == store_id,
        DemandForecastLog.evaluated_at.isnot(None),
    ).count()

    recon = reconcile_store_inventory(store_id)
    clarify_rate = (
        ((Decimal(clarifications) / Decimal(total_voice)) * Decimal("100")).quantize(Decimal("0.01"))
        if total_voice > 0
        else Decimal("0.00")
    )
    fallback_rate = (
        ((Decimal(degraded_turns) / Decimal(total_turns)) * Decimal("100")).quantize(Decimal("0.01"))
        if total_turns > 0
        else Decimal("0.00")
    )

    return api_success(
        {
            "store_id": store_id,
            "voice_sessions_total": total_voice,
            "voice_clarification_rate_pct": str(clarify_rate),
            "chat_turns_total": total_turns,
            "llm_degraded_rate_pct": str(fallback_rate),
            "forecasts_evaluated_count": evaluated_forecasts,
            "ledger_reconciled": bool(recon["is_reconciled"]),
            "ledger_discrepancies": len(recon["discrepancies"]),
        },
        status_code=200,
    )
