import json
import uuid
from flask import Blueprint, request, jsonify
from flask_login import login_required, current_user
from datetime import datetime, timezone
from app.extensions import db
from app.models.chat_session import ChatSession
from app.models.chat_turn import ChatTurn
from app.utils.decorators import get_active_store_id
from app.services.confirm_parser import process_incoming_confirmation
from app.services.chat_executor import execute_pending_actions, recover_stuck_session

chat_bp = Blueprint('chat', __name__, url_prefix='/api/v1/chat')

@chat_bp.route('/turn', methods=['POST'])
@login_required
def chat_turn():
    """
    POST /api/v1/chat/turn
    Core interaction endpoint for Action Chatbot (text or voice input).
    Handles confirmation processing when session is awaiting_confirm.
    """
    store_id = get_active_store_id()
    data = request.get_json() or {}
    session_id = data.get('session_id')
    text = (data.get('text') or '').strip()
    source = data.get('source', 'text')

    if not session_id:
        return jsonify({"error": "SESSION_ID_REQUIRED", "message": "session_id is required."}), 400

    session = ChatSession.query.filter_by(
        session_id=session_id,
        store_id=store_id,
        user_id=current_user.user_id
    ).first()

    if not session:
        return jsonify({"error": "SESSION_NOT_FOUND", "message": "Chat session not found."}), 404

    # Startup recovery check for stuck 'executing' state
    if session.state == 'executing':
        recover_stuck_session(session)

    # If active draft bill ID passed in request, associate with session
    draft_id = data.get('draft_bill_id')
    if draft_id:
        session.active_draft_bill_id = draft_id
        db.session.commit()

    # ── Confirm Fast Path: Awaiting Confirmation ──
    if session.state == 'awaiting_confirm':
        intent, had_wake = process_incoming_confirmation(text)

        if intent == 'yes':
            # Execute pending action via shared path
            payload, status_code = execute_pending_actions(
                session_id=session_id,
                incoming_pending_id=session.pending_id,
                source=source,
                raw_text=text,
                store_id=store_id,
                user_id=current_user.user_id,
                user_role=current_user.role,
                lang=session.language
            )
            return jsonify(payload), status_code

        elif intent == 'no':
            # User explicitly rejected confirmation
            session.state = 'idle'
            session.pending_id = None
            session.pending_tool = None
            session.pending_params = None
            session.pending_expires_at = None
            db.session.commit()
            return jsonify({
                "status": "cancelled",
                "message": "Action cancel kar diya gaya."
            }), 200

        elif intent == 'mixed':
            return jsonify({
                "status": "clarification",
                "message": "Haan ya Nahi? Kripya saaf bataiye."
            }), 200

        elif intent == 'new_command':
            # Automatically cancel previous pending action
            session.state = 'idle'
            session.pending_id = None
            session.pending_tool = None
            session.pending_params = None
            session.pending_expires_at = None
            db.session.commit()
            if not text:
                return jsonify({
                    "status": "new_command_received",
                    "message": "Pichla pending action cancel ho gaya."
                }), 200
            # Otherwise proceed to execute the new utterance below

    # ── Command Processing (New Utterance / Fallthrough) ──
    incoming_actions = data.get('actions')
    free_text_reply = None

    if not incoming_actions:
        if not text:
            return jsonify({
                "status": "ok",
                "session": session.to_dict(),
                "message": "Kuch boliye ya likhiye."
            }), 200

        # Fast local intent matcher (sub-millisecond short-circuit for common queries)
        from app.services.chat_fast_matcher import match_local_fast_intent
        fast_actions, fast_reply = match_local_fast_intent(text, session)
        if fast_actions is not None or fast_reply is not None:
            incoming_actions = fast_actions
            free_text_reply = fast_reply
        else:
            try:
                from app.services.chat_gemini_client import interpret_turn_with_gemini
                from app.services.gemini_limiter import QuotaExhaustedError, ConfigurationError
                incoming_actions, free_text_reply = interpret_turn_with_gemini(text, session, lang=session.language)
            except QuotaExhaustedError:
                return jsonify({
                    "status": "degraded",
                    "reply": "Aaj ka AI quota pura ho gaya hai. Aap standard buttons use kar sakte hain."
                }), 200
            except ConfigurationError:
                free_text_reply = "AI service configure nahi hai. Direct command actions use karein."
            except Exception as e:
                import logging
                logging.getLogger(__name__).exception("Chat turn Gemini error: %s", e)
                free_text_reply = "AI service abhi uplabdh nahi hai. Kripya dubara koshish karein."

    if not incoming_actions and free_text_reply:
        turn = ChatTurn(
            turn_id=str(uuid.uuid4()),
            session_id=session.session_id,
            user_message=text,
            bot_reply=free_text_reply,
            source=source,
            turn_status='ok'
        )
        db.session.add(turn)
        db.session.commit()
        return jsonify({
            "status": "success",
            "reply": free_text_reply,
            "session": session.to_dict()
        }), 200

    if incoming_actions:
        from app.services.chat_disambiguation import process_multi_action_turn
        from app.services.gemini_limiter import RoleForbiddenError
        try:
            payload, status_code = process_multi_action_turn(
                action_items=incoming_actions,
                session=session,
                user_role=current_user.role,
                raw_text=text,
                lang=session.language
            )
        except RoleForbiddenError as rfe:
            return jsonify({
                "error": "ROLE_FORBIDDEN",
                "message": str(rfe)
            }), 403
        from app.utils.decimal_math import decimal_json_dumps
        turn = ChatTurn(
            turn_id=str(uuid.uuid4()),
            session_id=session.session_id,
            user_message=text,
            bot_reply=payload.get('reply', ''),
            source=source,
            turn_status='proposed' if payload.get('status') == 'awaiting_confirm' else 'ok',
            tool_calls_json=decimal_json_dumps(incoming_actions)
        )
        db.session.add(turn)
        db.session.commit()
        return jsonify(payload), status_code

    return jsonify({
        "status": "ok",
        "session": session.to_dict(),
        "message": "Turn processed."
    }), 200

@chat_bp.route('/confirm', methods=['POST'])
@login_required
def chat_confirm():
    """
    POST /api/v1/chat/confirm
    Confirms a proposed pending action (typically triggered by UI button tap).
    Buttons send pending_id in payload for verification.
    """
    store_id = get_active_store_id()
    data = request.get_json() or {}
    session_id = data.get('session_id')
    incoming_pending_id = data.get('pending_id')
    source = data.get('source', 'button')

    if not session_id:
        return jsonify({"error": "SESSION_ID_REQUIRED", "message": "session_id is required."}), 400

    session = ChatSession.query.filter_by(
        session_id=session_id,
        store_id=store_id,
        user_id=current_user.user_id
    ).first()

    if not session:
        return jsonify({"error": "SESSION_NOT_FOUND", "message": "Chat session not found."}), 404

    payload, status_code = execute_pending_actions(
        session_id=session_id,
        incoming_pending_id=incoming_pending_id,
        source=source,
        raw_text=data.get('text'),
        store_id=store_id,
        user_id=current_user.user_id,
        user_role=current_user.role,
        lang=session.language
    )
    return jsonify(payload), status_code

@chat_bp.route('/cancel', methods=['POST'])
@login_required
def chat_cancel():
    """
    POST /api/v1/chat/cancel
    Cancels a proposed pending action and resets session state to idle.
    """
    store_id = get_active_store_id()
    data = request.get_json() or {}
    session_id = data.get('session_id')

    if not session_id:
        return jsonify({"error": "SESSION_ID_REQUIRED", "message": "session_id is required."}), 400

    session = ChatSession.query.filter_by(
        session_id=session_id,
        store_id=store_id,
        user_id=current_user.user_id
    ).first()

    if not session:
        return jsonify({"error": "SESSION_NOT_FOUND", "message": "Chat session not found."}), 404

    session.state = 'idle'
    session.pending_id = None
    session.pending_tool = None
    session.pending_params = None
    session.pending_reply = None
    session.pending_expires_at = None
    db.session.commit()

    return jsonify({
        "status": "cancelled",
        "message": "Pending action cancelled."
    }), 200

@chat_bp.route('/session', methods=['GET', 'POST'])
@login_required
def chat_session():
    """
    GET/POST /api/v1/chat/session
    Retrieves or initializes the active ChatSession for the current user and store.
    """
    store_id = get_active_store_id()
    force_new = (request.args.get('new') == 'true') or bool((request.get_json(silent=True) or {}).get('force_new'))

    session = None
    if not force_new:
        session = ChatSession.query.filter_by(
            store_id=store_id,
            user_id=current_user.user_id
        ).order_by(ChatSession.updated_at.desc()).first()

    if not session:
        session = ChatSession(
            session_id=str(uuid.uuid4()),
            store_id=store_id,
            user_id=current_user.user_id,
            language='hi'
        )
        db.session.add(session)
        db.session.commit()

    return jsonify({"session": session.to_dict()}), 200

@chat_bp.route('/history', methods=['GET'])
@login_required
def chat_history():
    """
    GET /api/v1/chat/history?session_id=<id>
    Fetches chat turns for the specified session within the active store.
    """
    store_id = get_active_store_id()
    session_id = request.args.get('session_id')

    if not session_id:
        return jsonify({"error": "SESSION_ID_REQUIRED", "message": "session_id query param required."}), 400

    session = ChatSession.query.filter_by(
        session_id=session_id,
        store_id=store_id,
        user_id=current_user.user_id
    ).first()

    if not session:
        return jsonify({"error": "SESSION_NOT_FOUND", "message": "Session not found."}), 404

    turns = ChatTurn.query.filter_by(session_id=session_id).order_by(ChatTurn.created_at.asc()).all()
    return jsonify({
        "session_id": session_id,
        "turns": [t.to_dict() for t in turns]
    }), 200
