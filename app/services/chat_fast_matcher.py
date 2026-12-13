import re
from typing import List, Dict, Any, Tuple, Optional
from app.models.chat_session import ChatSession

def match_local_fast_intent(
    raw_text: str,
    session: Optional[ChatSession] = None
) -> Tuple[Optional[List[Dict[str, Any]]], Optional[str]]:
    """
    Sub-millisecond local regex & keyword matcher for common merchant operations.
    Short-circuits before calling Gemini to eliminate network latency for common actions,
    chip clicks, and frequent business queries.
    Returns (action_items, free_text_reply).
    If no match, returns (None, None) to fall through to Gemini.
    """
    if not raw_text:
        return None, None

    # Clean text: lowercase and strip punctuation
    t = raw_text.lower().replace('?', ' ').replace('!', ' ').replace('.', ' ').strip()
    t = re.sub(r'\s+', ' ', t)

    # 1. Greetings
    if t in ('hi', 'hello', 'hey', 'namaste', 'namaskar', 'pranam', 'ram ram', 'kem cho', 'kasa ahes'):
        return [], "Namaste sir! Main aapka Chotu assistant hoon. Boliye, aaj kya help karun?"

    # 2. Today's sales / revenue
    if re.search(r'\b(today[\'s]*\s+sales?|today\s+revenue|aaj\s+(?:ki\s+)?sale|aaj\s+kitni\s+sale|aaj\s+ka\s+galla|aaj\s+ka\s+bikri)\b', t):
        return [{"tool": "tool_sales_query", "params": {"date_range": "today"}}], None

    # 3. Yesterday's sales
    if re.search(r'\b(yesterday[\'s]*\s+sales?|kal\s+(?:ki\s+)?sale|kal\s+kitni\s+sale|kal\s+ka\s+galla)\b', t):
        return [{"tool": "tool_sales_query", "params": {"date_range": "yesterday"}}], None

    # 4. Bill count
    if re.search(r'\b(bill\s+count|kitne\s+bill\s+bane|aaj\s+kitne\s+bill|kitne\s+bill\s+hue)\b', t):
        return [{"tool": "tool_sales_query", "params": {"date_range": "today"}}], None

    # 5. Top selling product
    if re.search(r'\b(top\s+selling|top\s+products?|sabse\s+zyada\s+kya\s+bika|sabse\s+jyada\s+kya\s+bika|best\s+selling)\b', t):
        return [{"tool": "tool_top_products", "params": {"date_range": "today", "limit": 5}}], None

    # 6. Low stock items (ignore "lost sale ... out of stock" statements)
    if re.search(r'\b(low\s+stock|kam\s+stock|kya\s+khatam\s+hone\s+wala\s+hai|out\s+of\s+stock|kya\s+kam\s+hai)\b', t) and not re.search(r'\b(lost\s+sale|customer|maanga|\d+)\b', t):
        return [{"tool": "tool_low_stock_query", "params": {}}], None

    # 7. Customer udhaar queries (Granular semantics)
    # 7a. Highest / Most Udhaar (Max ranking)
    if re.search(r'\b(sabse\s+(?:zyada|jyada|bada)\s+udhaar|highest\s+(?:pending\s+)?udhaar|most\s+(?:pending\s+)?(?:udhaar|credit)|who\s+has\s+the\s+most\s+(?:pending\s+)?(?:udhaar|credit)|kiska\s+sabse\s+(?:zyada|jyada)\s+udhaar|sarvat\s+jaast\s+udhaar)\b', t):
        return [{"tool": "tool_list_udhaar_customers", "params": {"operation": "max", "limit": 1}}], None

    # 7b. Top N udhaar
    m_top_u = re.search(r'\btop\s*(\d+)\s+(?:udhaar|khata|pending\s+credit)\b', t)
    if m_top_u:
        return [{"tool": "tool_list_udhaar_customers", "params": {"operation": "top", "limit": int(m_top_u.group(1))}}], None

    # 7c. Threshold filter (e.g. "1000 se zyada udhaar", "udhaar greater than 1000")
    m_thresh = re.search(r'(?:₹|rs\.?|inr)?\s*(\d+(?:\.\d+)?)\s*(?:se\s+zyada|se\s+jyada|se\s+adhik|above|greater\s+than)\s+udhaar\b', t) or re.search(r'\budhaar\s+(?:greater\s+than|above|more\s+than)\s*(?:₹|rs\.?|inr)?\s*(\d+(?:\.\d+)?)\b', t)
    if m_thresh:
        from app.utils.decimal_math import to_money
        val = to_money(m_thresh.group(1) or m_thresh.group(2))
        return [{"tool": "tool_list_udhaar_customers", "params": {"operation": "threshold", "min_balance": val}}], None

    # 7d. General / All Customer udhaar / Khata list
    if re.search(r'\b(customer\s+udhaar|udhaar\s+list|kiska\s+udhaar|pending\s+udhaar|khata\s+list|udhaar\s+batao|kis\s+kiska\s+udhaar|sab(?:hi)?\s+(?:customers?\s+ka\s+)?udhaar)\b', t):
        return [{"tool": "tool_list_udhaar_customers", "params": {}}], None

    # 8. Cart / Bill Controls
    # 8a. Remove last item
    if re.search(r'\b(last\s+item\s+(?:hatao|hata\s+do|nikalo)|pichla\s+item\s+(?:hatao|hata\s+do|nikalo)|aakhiri\s+item\s+(?:hatao|hata\s+do)|remove\s+last\s+item)\b', t):
        return [{"tool": "tool_remove_last_item", "params": {}}], None

    # 8b. Item removal from cart / bill
    m_rem = re.search(r'^(?:bill\s+se\s+|cart\s+se\s+)?(?:(\d+(?:\.\d+)?)\s+)?([a-zA-Z0-9\u0900-\u097F\s]+?)\s+(?:hata\s+do|hatao|nikal\s+do|remove\s+karo|delete\s+karo)$', t)
    if not m_rem:
        m_rem = re.search(r'^(?:remove|delete)\s+(?:(\d+(?:\.\d+)?)\s+)?([a-zA-Z0-9\u0900-\u097F\s]+?)(?:\s+from\s+(?:bill|cart))?$', t)
    if m_rem:
        qty_str = m_rem.group(1)
        prod_target = m_rem.group(2).strip()
        prod_target = re.sub(r'^(bill\s+se|cart\s+se)\s+', '', prod_target).strip()
        if prod_target and prod_target not in ('item', 'items', 'pichla', 'last', 'sab', 'all', 'pichla item', 'last item'):
            rem_params = {"target": prod_target}
            if qty_str:
                from app.utils.decimal_math import to_qty
                rem_params["quantity"] = to_qty(qty_str)
            return [{"tool": "tool_remove_cart_item", "params": rem_params}], None

    if re.search(r'\b(clear\s+cart|cart\s+khali|clear\s+bill|khali\s+karo\s+cart)\b', t):
        return [{"tool": "tool_clear_cart", "params": {}}], None

    if re.search(r'\b(undo|undo\s+karo|wapas\s+lo|pichla\s+action\s+hatao)\b', t):
        return [{"tool": "tool_undo_last_cart_edit", "params": {}}], None

    if re.search(r'\b(cart\s+summary|cart\s+me\s+kya\s+hai|bill\s+summary|show\s+cart)\b', t):
        return [{"tool": "tool_cart_summary", "params": {}}], None

    if re.search(r'\b(last\s+bill|pichla\s+bill|aakhiri\s+bill|previous\s+bill)\b', t):
        return [{"tool": "tool_last_bill", "params": {}}], None

    if re.search(r'\b(confirm\s+bill|bill\s+banao|checkout|save\s+bill)\b', t):
        return [{"tool": "tool_confirm_bill", "params": {}}], None

    # 9. Specific Customer Khata balance e.g. "rahul ka udhaar kitna hai", "udhaar of suresh"
    m_cust = re.search(r'\b([a-zA-Z\u0900-\u097F]+)\s+(?:ka|ki|ke)\s+(?:udhaar|khata|balance|baaki)\b', t)
    if (
        m_cust
        and m_cust.group(1).lower() not in ('kiska', 'customer', 'pending', 'total')
        and not re.search(r'\b(likho|packet|packets|kilo|kg|litre|liter|gram|bottle|box|dozen)\b', t)
    ):
        return [{"tool": "tool_khata_balance", "params": {"customer_name": m_cust.group(1).title()}}], None

    # 10. Specific Product Stock e.g. "sugar ka stock", "sugar ka stock kitna hai", "stock of parle g", "fortune oil kitna bacha hai"
    m_stock = None if re.search(r'\b(lost\s+sale|out\s+of\s+stock|nahi|maanga)\b', t) else re.search(r'^(?:check\s+)?([a-zA-Z0-9\s]+?)\s+(?:(?:ka|ki|ke)?\s*stock(?:\s+kitna\s+hai|\s+kitna\s+bacha\s+hai)?|kitna\s+bacha\s+hai|kitna\s+hai)$', t)
    if m_stock:
        prod_candidate = m_stock.group(1).strip()
        prod_candidate = re.sub(r'\b(ka|ki|ke|stock)\b', '', prod_candidate).strip()
        if prod_candidate and prod_candidate.lower() not in ('low', 'kam', 'out of', 'sabka'):
            return [{"tool": "tool_stock_query", "params": {"product_name": prod_candidate}}], None

    m_stock2 = re.search(r'^(?:stock|inventory)\s+(?:of\s+)?([a-zA-Z0-9\s]+)$', t)
    if m_stock2:
        prod_candidate = m_stock2.group(1).strip()
        if prod_candidate and prod_candidate.lower() not in ('low', 'items', 'query'):
            return [{"tool": "tool_stock_query", "params": {"product_name": prod_candidate}}], None

    return None, None
