import json
import uuid
from datetime import datetime, timezone
from typing import Tuple, Dict, Any, List
from app.extensions import db
from app.models import ChatSession, ChatActionLog, IdempotencyKey, BillingIdempotency
from app.services.chat_tools import ToolRouter, HIGH_RISK_TOOLS
from app.services.confirm_parser import strip_wake_phrase
from app.utils.decimal_math import decimal_json_dumps, to_decimal

def execute_pending_actions(
    session_id: str,
    incoming_pending_id: str | None,
    source: str,
    raw_text: str | None,
    store_id: int,
    user_id: int,
    user_role: str,
    lang: str = 'hi'
) -> Tuple[Dict[str, Any], int]:
    """
    Unified execution engine for single and multi-actions.
    Shared by both /turn (voice/typed confirm) and /confirm (button taps).
    Returns (response_payload, http_status_code).
    Uses 409 for state/pending mismatches and 422 for missing wake phrase on high-risk voice (not 403).
    """
    session = db.session.get(ChatSession, session_id)
    if not session or session.store_id != store_id or session.user_id != user_id:
        return {"error": "SESSION_NOT_FOUND", "message": "Session not found."}, 404

    # 1. Expiry check before CAS
    expires_at = session.pending_expires_at
    if expires_at:
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) > expires_at:
            session.state = 'idle'
            session.pending_id = None
            session.pending_tool = None
            session.pending_params = None
            session.pending_expires_at = None
            db.session.commit()
            return {
                "error": "PENDING_EXPIRED",
                "message": "Action expire ho gaya hai. Dobara boliye."
            }, 409

    # 2. Button vs Voice/Typed pending_id validation (Point 4)
    if source == 'button':
        if not incoming_pending_id or incoming_pending_id != session.pending_id:
            return {
                "error": "PENDING_ID_MISMATCH",
                "message": "Action pehle hi process ya cancel ho chuka hai."
            }, 409

    effective_pending_id = session.pending_id
    if not effective_pending_id or session.state != 'awaiting_confirm':
        return {
            "error": "NO_PENDING_ACTION",
            "message": "Koi pending action confirm hone ke liye nahi hai."
        }, 409

    # Load Action List (single action = list of 1) (Point 5)
    raw_params = session.pending_params or '[]'
    try:
        loaded_actions = json.loads(raw_params)
    except Exception:
        loaded_actions = []

    if isinstance(loaded_actions, list):
        actions_list = loaded_actions
    elif isinstance(loaded_actions, dict):
        actions_list = [loaded_actions]
    else:
        actions_list = []

    # If pending_params had tool/params directly
    if not actions_list and session.pending_tool:
        actions_list = [{
            "tool": session.pending_tool,
            "params": loaded_actions if isinstance(loaded_actions, dict) else {}
        }]

    # 3. Enforce risk-tier in shared execute path (Point 3)
    is_high_risk = any(a.get('tool') in HIGH_RISK_TOOLS for a in actions_list)
    if is_high_risk:
        if source == 'voice':
            # Voice sources require the wake phrase in the text (server-verified using shared aliases)
            _, had_wake = strip_wake_phrase(raw_text or "")
            if not had_wake:
                return {
                    "error": "WAKE_PHRASE_REQUIRED_FOR_HIGH_RISK_VOICE",
                    "message": "Stock ya paise ke liye 'Hey Chotu haan' bolo ya button dabao."
                }, 422
        elif source not in ('button', 'text'):
            return {
                "error": "INVALID_CONFIRM_SOURCE",
                "message": "Is action ke liye button ya typed text use karein."
            }, 422

    # 4. Atomic CAS: state awaiting_confirm -> executing
    rows = db.session.execute(
        db.update(ChatSession)
        .where(
            ChatSession.session_id == session_id,
            ChatSession.state == 'awaiting_confirm',
            ChatSession.pending_id == effective_pending_id,
        )
        .values(state='executing')
        .execution_options(synchronize_session=False)
    ).rowcount
    db.session.commit()

    if rows == 0:
        return {
            "error": "CONCURRENT_MODIFICATION",
            "message": "Action pehle hi process ho chuka hai."
        }, 409

    executed_results = []
    failed_action = None
    turn_id = str(uuid.uuid4())

    try:
        # Point 5: Always iterate list; stop at first failure; partial-success report
        for idx, item in enumerate(actions_list):
            tool_name = item.get('tool')
            params = item.get('params', {})
            action_key = f"{effective_pending_id}:{idx}:{tool_name}"

            # Step A: Per-item role check
            ToolRouter.check_role(tool_name, params, user_role)

            # Step B: Per-item before-value re-check
            expected_before = item.get('before')
            if expected_before is not None:
                current_before = ToolRouter.fetch_before_values(tool_name, params, store_id)
                if current_before is not None and to_decimal(current_before) != to_decimal(expected_before):
                    raise ValueError(
                        f"State conflict on {tool_name}: value changed from {expected_before} to {current_before}"
                    )

            # Step C: Idempotency check for existing success
            existing = ChatActionLog.query.filter_by(action_key=action_key).first()
            if existing and existing.status == 'success':
                executed_results.append({
                    "tool": tool_name,
                    "result": json.loads(existing.result_json) if existing.result_json else {}
                })
                continue

            # Step D: Insert 'started' log row before execution
            log_entry = ChatActionLog(
                action_key=action_key,
                turn_id=turn_id,
                session_id=session_id,
                store_id=store_id,
                tool_name=tool_name,
                params_json=decimal_json_dumps(params),
                status='started'
            )
            db.session.add(log_entry)
            db.session.commit()

            # Step E: Execute
            try:
                res = ToolRouter.execute(
                    tool_name,
                    params,
                    store_id=store_id,
                    user_id=user_id,
                    user_role=user_role,
                    turn_id=turn_id,
                    idempotency_key=action_key,
                    lang=lang,
                    active_draft_bill_id=session.active_draft_bill_id
                )
                log_entry.status = 'success'
                log_entry.result_json = decimal_json_dumps(res)
                db.session.commit()
                executed_results.append({"tool": tool_name, "result": res})
            except Exception as step_err:
                # Point 8: rollback() before updating the log in except
                db.session.rollback()
                log_entry.status = 'failed'
                log_entry.result_json = json.dumps({"error": str(step_err)})
                db.session.commit()
                failed_action = {"tool": tool_name, "error": str(step_err), "index": idx}
                break  # STOP AT FIRST FAILURE

        # Reset session state to idle
        session.state = 'idle'
        session.pending_id = None
        session.pending_tool = None
        session.pending_params = None
        session.pending_expires_at = None
        db.session.commit()

        if failed_action:
            return {
                "status": "partial_failure",
                "succeeded": executed_results,
                "failed": failed_action,
                "message": f"{len(executed_results)} action complete hue, lekin {failed_action['tool']} fail ho gaya: {failed_action['error']}"
            }, 200

        return {
            "status": "success",
            "results": executed_results,
            "message": "Action successfully execute ho gaya."
        }, 200

    finally:
        # Guarantee session state leaves 'executing'
        try:
            curr = db.session.get(ChatSession, session_id)
            if curr and curr.state == 'executing':
                curr.state = 'idle'
                db.session.commit()
        except Exception:
            pass

def recover_stuck_session(session: ChatSession):
    """
    State-based recovery for engine-committing tools (Point 8).
    If a previous execution crashed while in 'executing' state, inspects
    committed domain records and reconciles ChatActionLog to 'success'.
    """
    if session.state != 'executing':
        return

    started_logs = ChatActionLog.query.filter(
        ChatActionLog.session_id == session.session_id,
        ChatActionLog.status == 'started'
    ).all()

    for entry in started_logs:
        if entry.tool_name == 'tool_confirm_bill':
            idem_new = IdempotencyKey.query.filter_by(
                store_id=session.store_id, idempotency_key=entry.action_key
            ).first()
            if idem_new and idem_new.response_status == 200:
                entry.status = 'success'
                entry.result_json = idem_new.response_body
                db.session.commit()
                continue
            cache_key = f"{session.store_id}:{entry.action_key}"
            idem = BillingIdempotency.query.filter_by(cache_key=cache_key).first()
            if idem:
                entry.status = 'success'
                entry.result_json = idem.response_json
                db.session.commit()
                continue

        # If not confirmed committed by engine, reconcile to failed
        entry.status = 'failed'
        entry.result_json = json.dumps({"error": "SERVER_INTERRUPTED_RECOVERED"})
        db.session.commit()

    session.state = 'idle'
    db.session.commit()
