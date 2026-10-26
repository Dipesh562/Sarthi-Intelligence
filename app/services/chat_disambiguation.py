import json
import re
from typing import List, Dict, Any, Tuple, Optional
from app.extensions import db
from app.models import Product, Customer, DraftBill, ChatSession
from app.services.product_matching import ProductMatchingEngine
from app.services.chat_tools import ToolRouter, READ_TOOLS, HIGH_RISK_TOOLS
from app.services.chat_write_tools import ChatWriteTools, CONFIRM_REQUIRED_TOOLS, IMMEDIATE_WRITE_TOOLS

CART_KEYWORDS = frozenset({'cart', 'bill', 'order', 'parchi', 'बिल', 'कार्ट', 'पर्ची', 'ऑर्डर'})
STOCK_KEYWORDS = frozenset({'stock', 'godown', 'dukaan', 'dukan', 'inventory', 'स्टॉक', 'गोदाम', 'दुकान'})
CONFIRM_TOOLS = frozenset({'tool_manage_stock', 'tool_set_price', 'tool_manage_khata'})


def _same_target(action_a: dict, action_b: dict) -> bool:
    """
    Plan § 7.3: Compares resolved IDs for confirm-required tools.
    Cart tools are EXEMPT. Compares resolved product/customer IDs.
    """
    t_a = action_a.get('tool')
    t_b = action_b.get('tool')

    if t_a not in CONFIRM_TOOLS or t_b not in CONFIRM_TOOLS:
        return False  # Cart tools and other tools exempt

    p_a = action_a.get('resolved_product_id')
    p_b = action_b.get('resolved_product_id')
    if p_a and p_b and p_a == p_b:
        return True

    c_a = action_a.get('resolved_customer_id')
    c_b = action_b.get('resolved_customer_id')
    if c_a and c_b and c_a == c_b:
        return True

    return False


def resolve_pronouns(action_items: List[dict], session: ChatSession) -> Tuple[List[dict], Optional[Dict[str, Any]]]:
    """
    Resolves 'last' / pronoun references for customer and product deterministically [v7].
    If no previous entity exists in session, returns clarification payload.
    """
    resolved_actions = []

    for item in action_items:
        params = item.get('params', {})
        t_name = item.get('tool', '')

        # Customer pronoun resolution
        c_name = str(params.get('customer_name') or '').lower().strip()
        c_ref = str(params.get('customer_ref') or '').lower().strip()

        if c_name in ('last', 'uska', 'uske', 'unka', 'uski', 'त्यांचा', 'त्याचे') or c_ref == 'last':
            if session.last_referenced_customer_id:
                cust = db.session.get(Customer, session.last_referenced_customer_id)
                if cust:
                    params['customer_name'] = cust.name
                    item['resolved_customer_id'] = cust.customer_id
                else:
                    return [], {
                        "state": "awaiting_clarification",
                        "reply": "Kiske khate me? Customer ka naam bataiye."
                    }
            else:
                return [], {
                    "state": "awaiting_clarification",
                    "reply": "Kiske khate me? Customer ka naam bataiye."
                }

        # Product pronoun resolution
        p_name = str(params.get('product_name') or '').lower().strip()
        p_ref = str(params.get('product_ref') or '').lower().strip()

        if p_name in ('last', 'uska', 'uski', 'uska stock', 'त्याचा') or p_ref == 'last':
            if session.last_referenced_product_id:
                prod = db.session.get(Product, session.last_referenced_product_id)
                if prod:
                    params['product_name'] = prod.name
                    item['resolved_product_id'] = prod.product_id
                else:
                    return [], {
                        "state": "awaiting_clarification",
                        "reply": "Kaunse product ka? Product ka naam bataiye."
                    }
            else:
                return [], {
                    "state": "awaiting_clarification",
                    "reply": "Kaunse product ka? Product ka naam bataiye."
                }

        resolved_actions.append(item)

    return resolved_actions, None


def post_check_update_ambiguity(action_items: List[dict], utterance: str, session: ChatSession) -> Tuple[List[dict], Optional[Dict[str, Any]]]:
    """
    Disambiguates 'update <n> <product>' between cart and stock [v7].
    Maps params['value'] -> params['quantity'] when redirected to cart.
    """
    low_utt = (utterance or '').lower()
    has_cart_kw = any(kw in low_utt for kw in CART_KEYWORDS)
    has_stock_kw = any(kw in low_utt for kw in STOCK_KEYWORDS)

    updated_actions = []

    for item in action_items:
        t_name = item.get('tool')
        params = item.get('params', {})

        if t_name == 'tool_manage_stock':
            p_name = params.get('product_name')

            # Check if active draft bill has this product
            active_has_item = False
            if session.active_draft_bill_id:
                draft = DraftBill.query.filter_by(draft_bill_id=session.active_draft_bill_id, store_id=session.store_id).first()
                if draft:
                    items = json.loads(draft.line_items_json or '[]')
                    match = ProductMatchingEngine.match_product(store_id=session.store_id, raw_text=p_name or '')
                    pid = match["product"].product_id if (match.get("matched") and match.get("product")) else None
                    if any(i.get('product_id') == pid for i in items):
                        active_has_item = True

            if has_cart_kw or (active_has_item and not has_stock_kw and any(w in low_utt for w in ('bill', 'order', 'cart'))):
                # Redirect to cart quantity update
                item['tool'] = 'tool_update_cart_item_quantity'
                params['quantity'] = params.pop('value', 1.0)
                item['params'] = params
            elif active_has_item and not has_stock_kw and not has_cart_kw:
                # Ambiguous draft item edit: prompt once
                return [], {
                    "state": "awaiting_clarification",
                    "reply": f"Kya aap '{p_name}' ko bill/cart me badalna chahte hain ya dukaan ke stock me?"
                }

        updated_actions.append(item)

    return updated_actions, None


def process_multi_action_turn(
    action_items: List[dict],
    session: ChatSession,
    user_role: str,
    raw_text: str = "",
    lang: str = 'hi'
) -> Tuple[Dict[str, Any], int]:
    """
    Processes multi-action utterances (up to 3 actions) in two phases:
    1. Immediate reversible cart actions execute sequentially immediately.
    2. Any confirm-required action is bundled into ONE proposal card.
    """
    if not action_items:
        return {"error": "NO_ACTIONS", "reply": "Koi action samajh nahi aaya."}, 400

    # Cap to at most 3 actions
    actions_to_process = action_items[:3]

    # Pre-step: resolve pronouns
    actions_to_process, clar = resolve_pronouns(actions_to_process, session)
    if clar:
        session.state = 'awaiting_clarification'
        session.pending_reply = clar.get('reply')
        db.session.commit()
        return clar, 200

    # Pre-step: disambiguate stock vs cart
    actions_to_process, clar = post_check_update_ambiguity(actions_to_process, raw_text, session)
    if clar:
        session.state = 'awaiting_clarification'
        session.pending_reply = clar.get('reply')
        db.session.commit()
        return clar, 200

    # Role validation across ALL items
    for item in actions_to_process:
        ToolRouter.check_role(item['tool'], item.get('params', {}), user_role)

    # Check for same target conflict among confirm-required tools
    confirm_items = [a for a in actions_to_process if a['tool'] in CONFIRM_REQUIRED_TOOLS]
    for i in range(len(confirm_items)):
        for j in range(i + 1, len(confirm_items)):
            if _same_target(confirm_items[i], confirm_items[j]):
                return {
                    "state": "awaiting_clarification",
                    "reply": f"Ek hi utterance me ek hi product ya customer par do alag changes nahi ho sakte."
                }, 200

    immediate_items = [a for a in actions_to_process if a['tool'] not in CONFIRM_REQUIRED_TOOLS and a['tool'] not in READ_TOOLS]
    read_items = [a for a in actions_to_process if a['tool'] in READ_TOOLS]

    immediate_results = []

    # Execute read tools if any
    for r_item in read_items:
        res = ToolRouter.execute(
            r_item['tool'],
            r_item.get('params', {}),
            store_id=session.store_id,
            user_id=session.user_id,
            user_role=user_role,
            lang=lang,
            active_draft_bill_id=session.active_draft_bill_id
        )
        if isinstance(res, dict):
            if res.get('customer_id'):
                session.last_referenced_customer_id = res['customer_id']
                db.session.commit()
            if res.get('product_id'):
                session.last_referenced_product_id = res['product_id']
                db.session.commit()
        immediate_results.append({"tool": r_item['tool'], "result": res})

    # Execute immediate cart actions
    for imm in immediate_items:
        res = ToolRouter.execute(
            imm['tool'],
            imm.get('params', {}),
            store_id=session.store_id,
            user_id=session.user_id,
            user_role=user_role,
            lang=lang,
            active_draft_bill_id=session.active_draft_bill_id
        )
        # Update session active draft if created
        if isinstance(res, dict) and res.get('draft_bill_id'):
            session.active_draft_bill_id = res['draft_bill_id']
            db.session.commit()
        immediate_results.append({"tool": imm['tool'], "result": res})

    # If there are confirm-required actions, bundle into ONE proposal card
    if confirm_items:
        card = ChatWriteTools.propose_action(
            session=session,
            action_items=confirm_items,
            user_role=user_role,
            lang=lang
        )
        msg_parts = []
        if immediate_results:
            msg_parts.append(f"{len(immediate_results)} cart action ho gaye.")
        msg_parts.append(card['reply'])

        return {
            "status": "awaiting_confirm",
            "pending_id": card["pending_id"],
            "is_high_risk": card.get("is_high_risk", False),
            "card": card,
            "immediate_results": immediate_results,
            "reply": " ".join(msg_parts)
        }, 200

    # If only immediate actions or reads were executed
    replies = []
    has_failure = False
    failure_status = "failed"
    failure_msg = None
    latest_draft_bill = None

    for r in immediate_results:
        res_data = r.get('result', {})
        if isinstance(res_data, dict):
            # Capture latest draft bill if any
            if res_data.get('draft_bill'):
                latest_draft_bill = res_data['draft_bill']
            elif 'line_items' in res_data and 'total' in res_data:
                latest_draft_bill = res_data

            # Check status and failure
            st = res_data.get('status')
            if st in ('not_found', 'cart_empty', 'needs_clarification', 'failed', 'no_undo') or res_data.get('error'):
                has_failure = True
                failure_status = st or 'failed'
                failure_msg = res_data.get('reply') or res_data.get('message') or res_data.get('error')

            msg = res_data.get('reply') or res_data.get('message')
            if msg:
                replies.append(msg)

    if has_failure:
        summary_reply = " ".join(replies) if replies else (failure_msg or "Action poora nahi ho saka.")
        response_payload = {
            "status": failure_status,
            "results": immediate_results,
            "reply": summary_reply,
            "message": summary_reply
        }
        if latest_draft_bill:
            response_payload["draft_bill"] = latest_draft_bill
        return response_payload, 200

    summary_reply = " ".join(replies) if replies else "Action poora ho gaya."
    response_payload = {
        "status": "success",
        "results": immediate_results,
        "reply": summary_reply,
        "message": summary_reply
    }
    if latest_draft_bill:
        response_payload["draft_bill"] = latest_draft_bill
    return response_payload, 200
