import logging
import time
import uuid
from flask import Blueprint, request, jsonify, g
from flask_login import login_required, current_user
from app.extensions import db
from app.models import VoiceSession, Customer, Product
from app.services.stt_client import STTClient
from app.services.ai_orchestration import AIOrchestrationService
from app.services.product_matching import ProductMatchingEngine
from app.services.billing_engine import BillingEngine
from app.services.voice_feedback import VoiceFeedbackService
from app.services.cart_session import MerchantCartSession
from app.services.sarvam_tts_client import SarvamTTSClient
from app.utils.decorators import get_active_store_id

voice_bp = Blueprint('voice', __name__, url_prefix='/api/v1/voice')
logger = logging.getLogger(__name__)


@voice_bp.route('/transcribe', methods=['POST'])
@login_required
def transcribe():
    """
    POST /api/v1/voice/transcribe
    Accepts audio file upload, performs STT transcription, and records voice session.
    """
    session_id = request.form.get('session_id') or str(uuid.uuid4())
    language_hint = request.form.get('language_hint')

    audio_file = request.files.get('audio')
    audio_bytes = audio_file.read() if audio_file else b''
    audio_filename = audio_file.filename if audio_file else None

    # Fallback to plain text if passed in form for dev/testing
    raw_transcript_text = request.form.get('transcript_text')

    t_stt0 = time.perf_counter()
    stt_res = {}
    if raw_transcript_text:
        transcript = raw_transcript_text
        confidence = 0.95
        stt_provider = 'text_override'
    else:
        stt_res = STTClient.transcribe_audio(
            audio_bytes,
            filename=audio_filename,
            language_hint=language_hint,
            store_id=get_active_store_id(),
        )
        transcript = stt_res.get('transcript', '')
        confidence = stt_res.get('confidence', 0.0)
        stt_provider = stt_res.get('provider', 'sarvam')
    stt_latency_ms = int((time.perf_counter() - t_stt0) * 1000)

    if confidence < 0.6:
        retry_msg = VoiceFeedbackService.build_stt_failed_message()
        return jsonify({
            "status": "stt_failed",
            "message": retry_msg,
            "stt_latency_ms": stt_latency_ms,
            "fallback_to_web_speech": bool(stt_res.get("fallback_to_web_speech", False)),
            "error": {
                "code": stt_res.get("error") or "LOW_CONFIDENCE_TRANSCRIPTION",
                "message": retry_msg
            }
        }), 422

    # Save session
    session = VoiceSession(
        session_id=session_id,
        store_id=get_active_store_id(),
        user_id=current_user.user_id,
        transcript=transcript,
        confidence_score=confidence
    )
    db.session.add(session)
    db.session.commit()

    logger.info(
        "Voice transcribe completed: store_id=%s stt_provider=%s stt_latency_ms=%s",
        get_active_store_id(),
        stt_provider,
        stt_latency_ms,
    )

    return jsonify({
        "session_id": session_id,
        "transcript": transcript,
        "confidence": confidence,
        "stt_latency_ms": stt_latency_ms,
        "stt_provider": stt_provider,
    }), 200

@voice_bp.route('/process_bill', methods=['POST'])
@login_required
def process_voice_bill():
    """
    POST /api/v1/voice/process_bill (M11: End-to-End Voice Billing Integration)
    Accepts spoken text or audio -> parses AI intent -> matches products -> creates draft bill!
    """
    data = request.get_json() or {}
    transcript = data.get('transcript')
    session_id = data.get('session_id') or str(uuid.uuid4())

    retry_msg = VoiceFeedbackService.build_stt_failed_message()

    if not transcript:
        return jsonify({
            "status": "stt_failed",
            "message": retry_msg,
            "error": {
                "code": "VALIDATION_ERROR",
                "message": retry_msg
            }
        }), 400

    # Step 1: Fetch store cart session context & AI Intent/Entity Extraction
    session_ctx = MerchantCartSession.get_context(get_active_store_id())
    ai_res = AIOrchestrationService.understand_transcript(transcript, context=session_ctx)
    intent = ai_res.get('intent', 'create_bill')
    confidence = ai_res.get('confidence', 1.0)
    llm_provider_used = ai_res.get('llm_provider_used', 'local_parser')
    fallback_triggered = bool(ai_res.get('fallback_triggered', True))
    match_tier = ai_res.get('match_tier', 'tier3_local')

    if intent == 'nahi_tha':
        from app.services.lost_sale_service import LostSaleService
        logged_sales = []
        for it in (ai_res.get('items') or [{"raw_text": transcript.strip(), "quantity": 1}]):
            raw_text = (it.get('raw_text') or transcript).strip()
            if not raw_text:
                continue
            logged = LostSaleService.log_lost_sale(
                store_id=get_active_store_id(),
                user_id=current_user.user_id,
                raw_spoken_name=raw_text,
                requested_qty=it.get('quantity', 1),
                source='voice',
            )
            logged_sales.append(logged)
        return jsonify({
            "session_id": session_id,
            "status": "lost_sale_logged",
            "intent": "nahi_tha",
            "lost_sales": logged_sales,
            "telemetry": {
                "llm_provider_used": llm_provider_used,
                "fallback_triggered": fallback_triggered,
                "match_tier": match_tier,
            },
        }), 201

    if intent == 'maal_aaya':
        from app.services.stock_in_service import StockInService
        rate_val = ai_res.get('rate')
        resolved_items = []
        for it in ai_res.get('items') or []:
            raw_text = it.get('raw_text', '')
            match = ProductMatchingEngine.match_product(get_active_store_id(), raw_text)
            prod = match.get('product') if match.get('matched') else None
            resolved_items.append({
                "product_id": prod.product_id if prod else None,
                "product_name": prod.name if prod else raw_text,
                "quantity": it.get('quantity', 1),
                "unit": prod.unit if prod else it.get('unit', 'pc'),
                "unit_cost_price": rate_val,
            })
        draft_payload = StockInService.build_draft(get_active_store_id(), resolved_items)
        return jsonify({
            "session_id": session_id,
            "status": "stock_in_draft",
            "intent": "maal_aaya",
            "draft": draft_payload,
            "telemetry": {
                "llm_provider_used": llm_provider_used,
                "fallback_triggered": fallback_triggered,
                "match_tier": match_tier,
            },
        }), 200

    if intent in ['check_stock', 'business_query']:
        return jsonify({
            "session_id": session_id,
            "status": "query",
            "intent": intent,
            "message": f"Recognized intent: '{intent}'. Please use the Assistant tab for business queries."
        }), 200

    if confidence < 0.6:
        return jsonify({
            "status": "stt_failed",
            "message": retry_msg,
            "error": {
                "code": "LOW_CONFIDENCE_INTENT",
                "message": retry_msg
            }
        }), 422

    parsed_items = ai_res.get('items', [])
    cust_name = ai_res.get('customer_name')
    payment_status = ai_res.get('payment_status', 'paid')

    # Resolve customer if spoken
    resolved_customer_id = None
    if cust_name:
        cust = Customer.query.filter(
            Customer.store_id == get_active_store_id(),
            Customer.name.ilike(f"%{cust_name}%")
        ).first()
        if cust:
            resolved_customer_id = cust.customer_id
            MerchantCartSession.set_last_customer(get_active_store_id(), {"customer_id": cust.customer_id, "name": cust.name})

    # Step 2: Product Matching Engine for each raw item entity
    matched_items = []
    clarifications_needed = []
    product_match_tiers = []

    for item in parsed_items:
        raw_text = item.get('raw_text', '')
        quantity = item.get('quantity', 1.0)

        # Handle referential items e.g., "add 2 more", "aur do kilo"
        if item.get('is_reference') or raw_text.lower().strip() in ['more', 'aur', 'add more', 'do more', '2 more', 'aur do']:
            last_item_ref = MerchantCartSession.resolve_reference(get_active_store_id(), "item")
            if last_item_ref:
                raw_text = last_item_ref.get('raw_text') or last_item_ref.get('name') or raw_text

        match_result = ProductMatchingEngine.match_product(
            get_active_store_id(),
            raw_text,
            customer_id=resolved_customer_id,
        )
        product_match_tiers.append(match_result.get('stage') or ('unmatched' if not match_result.get('matched') else 'fuzzy'))

        if match_result['matched'] and match_result['product']:
            product = match_result['product']
            matched_items.append({
                "product_id": product.product_id,
                "quantity": quantity
            })
            MerchantCartSession.set_last_item(get_active_store_id(), {
                "product_id": product.product_id,
                "name": product.name,
                "raw_text": raw_text,
                "quantity": quantity
            })
        elif match_result['needs_clarification']:
            candidates = match_result.get('candidates', [])
            question = match_result.get('clarification_question')
            clarifications_needed.append({
                "raw_text": raw_text,
                "quantity": quantity,
                "question": question,
                "candidates": candidates,
                "speech_text": VoiceFeedbackService.build_clarification_speech_text(question, candidates)
            })
        else:
            question = f"Product '{raw_text}' not found in your inventory."
            clarifications_needed.append({
                "raw_text": raw_text,
                "quantity": quantity,
                "question": question,
                "candidates": [],
                "speech_text": VoiceFeedbackService.build_clarification_speech_text(question, [])
            })

    if not matched_items and not clarifications_needed:
        return jsonify({
            "status": "stt_failed",
            "message": retry_msg,
            "error": {
                "code": "NO_PRODUCTS_MATCHED",
                "message": retry_msg
            }
        }), 400

    if clarifications_needed:
        persisted_draft_id = MerchantCartSession.set_disambiguation_state(
            get_active_store_id(),
            {
                "clarifications": clarifications_needed,
                "partial_matched_items": matched_items,
            },
            draft_bill_id=data.get('draft_bill_id'),
        )
        telemetry = {
            "llm_provider_used": llm_provider_used,
            "fallback_triggered": fallback_triggered,
            "match_tier": match_tier,
            "product_match_tiers": product_match_tiers,
        }
        credit_warning = BillingEngine._resolve_credit_warning(get_active_store_id(), resolved_customer_id)
        logger.info("Voice process_bill clarification: store_id=%s %s", get_active_store_id(), telemetry)
        return jsonify({
            "session_id": session_id,
            "draft_bill_id": persisted_draft_id,
            "status": "needs_clarification",
            "clarifications": clarifications_needed,
            "partial_matched_items": matched_items,
            "credit_warning": credit_warning,
            "telemetry": telemetry,
        }), 200

    # Step 3: Deterministic Billing Engine -> Create or Update Draft Bill
    draft_bill_id = data.get('draft_bill_id')
    final_items = matched_items
    
    if draft_bill_id:
        existing_draft = BillingEngine.get_draft_bill(draft_bill_id, get_active_store_id())
        if existing_draft:
            # Extract existing items
            existing_items_input = [{'product_id': item['product_id'], 'quantity': item['quantity']} for item in existing_draft.get('line_items', [])]
            
            # Merge with new matched_items by aggregating quantities
            from app.utils.decimal_math import to_qty
            merged_items_dict = {}
            for item in existing_items_input + matched_items:
                pid = item['product_id']
                merged_items_dict[pid] = to_qty(merged_items_dict.get(pid, to_qty(0)) + to_qty(item['quantity']))
            
            final_items = [{'product_id': pid, 'quantity': qty} for pid, qty in merged_items_dict.items()]
            
            # Use existing customer if not newly resolved
            if not resolved_customer_id:
                resolved_customer_id = existing_draft.get('customer_id')
                
            # Void the old draft
            BillingEngine.void_draft_bill(draft_bill_id, get_active_store_id())

    draft_bill = BillingEngine.create_draft_bill(
        store_id=get_active_store_id(),
        items=final_items,
        customer_id=resolved_customer_id
    )
    MerchantCartSession.update_cart(
        get_active_store_id(), final_items, draft_bill_id=draft_bill['draft_bill_id']
    )
    MerchantCartSession.set_disambiguation_state(
        get_active_store_id(), None, draft_bill_id=draft_bill['draft_bill_id']
    )

    readback_text = VoiceFeedbackService.build_readback_text(draft_bill)
    telemetry = {
        "llm_provider_used": llm_provider_used,
        "fallback_triggered": fallback_triggered,
        "match_tier": match_tier,
        "product_match_tiers": product_match_tiers,
    }
    logger.info("Voice process_bill draft_created: store_id=%s %s", get_active_store_id(), telemetry)

    return jsonify({
        "session_id": session_id,
        "status": "draft_created",
        "payment_status": payment_status,
        "draft_bill": draft_bill,
        "credit_warning": draft_bill.get("credit_warning"),
        "readback_text": readback_text,
        "telemetry": telemetry,
    }), 201

@voice_bp.route('/feedback', methods=['POST'])
@login_required
def voice_feedback():
    """
    POST /api/v1/voice/feedback
    Records merchant clarification feedback to learn product synonyms.
    """
    data = request.get_json() or {}
    spoken_text = data.get('spoken_text')
    product_id = data.get('chosen_product_id')

    if not spoken_text or not product_id:
        return jsonify({"status": "error", "message": "spoken_text and chosen_product_id are required"}), 400

    store_id = get_active_store_id()
    product = Product.query.filter_by(product_id=product_id, store_id=store_id).first()
    if not product:
        return jsonify({
            "status": "error",
            "error": {
                "code": "PRODUCT_NOT_FOUND",
                "message": f"Product with ID {product_id} not found."
            }
        }), 404

    synonym = ProductMatchingEngine.record_merchant_correction(
        store_id=store_id,
        spoken_text=spoken_text,
        product_id=product_id
    )

    return jsonify({
        "status": "success",
        "message": f"Learned synonym '{spoken_text}' -> Product ID {product_id}",
        "evidence_count": synonym.evidence_count if synonym else 1
    }), 200

@voice_bp.route('/tts', methods=['POST'])
@login_required
def text_to_speech():
    """
    POST /api/v1/voice/tts
    Synthesizes speech using Sarvam AI API (Aayan voice persona for Chotu AI).
    Accepts: { text: str, language_code?: str, speaker?: str, model?: str, pace?: float }
    Returns: JSON with { status, audio_base64, mime_type, speaker, model, cached }
    """
    data = request.get_json() or {}
    text = (data.get('text') or '').strip()
    if not text:
        return jsonify({"status": "error", "message": "Text is required", "audio_base64": None}), 400

    language_code = data.get('language_code') or 'hi-IN'
    speaker = data.get('speaker')
    model = data.get('model')
    pace = data.get('pace')

    result = SarvamTTSClient.synthesize_speech(
        text=text,
        language_code=language_code,
        speaker=speaker,
        model=model,
        pace=pace
    )
    return jsonify(result), 200


