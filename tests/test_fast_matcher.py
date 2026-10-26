import pytest
from app.services.chat_fast_matcher import match_local_fast_intent

def test_fast_matcher_chips():
    # 1. Today's sales
    acts, reply = match_local_fast_intent("Today's sales?")
    assert acts == [{"tool": "tool_sales_query", "params": {"date_range": "today"}}]
    assert reply is None

    # 2. Yesterday's sales
    acts, reply = match_local_fast_intent("Yesterday's sales?")
    assert acts == [{"tool": "tool_sales_query", "params": {"date_range": "yesterday"}}]
    assert reply is None

    # 3. Bill count
    acts, reply = match_local_fast_intent("Today's bill count?")
    assert acts == [{"tool": "tool_sales_query", "params": {"date_range": "today"}}]
    assert reply is None

    # 4. Top selling product
    acts, reply = match_local_fast_intent("Top selling product?")
    assert acts == [{"tool": "tool_top_products", "params": {"date_range": "today", "limit": 5}}]
    assert reply is None

    # 5. Low stock items
    acts, reply = match_local_fast_intent("Low stock items?")
    assert acts == [{"tool": "tool_low_stock_query", "params": {}}]
    assert reply is None

    # 6. Customer udhaar
    acts, reply = match_local_fast_intent("Customer udhaar?")
    assert acts == [{"tool": "tool_list_udhaar_customers", "params": {}}]
    assert reply is None

    # 7. Clear cart & Undo
    acts, reply = match_local_fast_intent("Clear cart")
    assert acts == [{"tool": "tool_clear_cart", "params": {}}]

    acts, reply = match_local_fast_intent("Undo")
    assert acts == [{"tool": "tool_undo_last_cart_edit", "params": {}}]

def test_fast_matcher_conversational_and_entities():
    # Greeting
    acts, reply = match_local_fast_intent("hello")
    assert acts == []
    assert "Namaste" in reply

    # Customer udhaar query
    acts, reply = match_local_fast_intent("rahul ka udhaar kitna hai")
    assert acts == [{"tool": "tool_khata_balance", "params": {"customer_name": "Rahul"}}]

    # Product stock query
    acts, reply = match_local_fast_intent("sugar ka stock kitna hai")
    assert acts == [{"tool": "tool_stock_query", "params": {"product_name": "sugar"}}]

    # Unmatched falls through to Gemini
    acts, reply = match_local_fast_intent("write an essay about economics")
    assert acts is None
    assert reply is None
