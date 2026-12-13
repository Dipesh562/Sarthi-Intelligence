from __future__ import annotations

import ast
from decimal import Decimal
from pathlib import Path

from app.services.ai_orchestration import AIOrchestrationService
from app.services.local_intent_parser import LocalIntentParser


def test_no_float_in_local_intent_parser():
    src = Path("app/services/local_intent_parser.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    float_calls = [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "float"
    ]
    assert float_calls == []


def test_counter_billing_and_khata_credit_attribution():
    res = LocalIntentParser.parse("Rahul ke khate me 2 kilo sugar aur aadha liter milk likho")
    assert res["intent"] == "create_bill"
    assert res["payment_status"] == "udhaar"
    assert res["customer_name"] == "Rahul"
    assert len(res["items"]) == 2
    assert res["items"][0]["quantity"] == Decimal("2")
    assert res["items"][0]["unit"] == "kg"
    assert "sugar" in res["items"][0]["raw_text"]
    assert res["items"][1]["quantity"] == Decimal("0.5")
    assert res["items"][1]["unit"] == "litre"
    assert Decimal("0.75") <= res["confidence"] <= Decimal("0.90")


def test_khata_payment_and_balance_queries():
    pay1 = LocalIntentParser.parse("रमेश ने ५०० रुपये उधार जमा किए")
    assert pay1["intent"] == "record_payment"
    assert pay1["customer_name"] == "Ramesh"
    assert pay1["amount"] == Decimal("500.00")

    pay2 = LocalIntentParser.parse("Record 250 payment from Anil")
    assert pay2["intent"] == "record_payment"
    assert pay2["customer_name"] == "Anil"
    assert pay2["amount"] == Decimal("250.00")

    bal1 = LocalIntentParser.parse("सुरेश का कितना उधार बाकी है?")
    assert bal1["intent"] == "business_query"
    assert bal1["customer_name"] == "Suresh"

    bal2 = LocalIntentParser.parse("Anil ke khata me 1 packet red label tea likho")
    assert bal2["intent"] == "create_bill"
    assert bal2["payment_status"] == "udhaar"


def test_stock_check_cart_control_maal_aaya_and_nahi_tha():
    stk = LocalIntentParser.parse("मैगी का स्टॉक कितना बचा है")
    assert stk["intent"] == "check_stock"
    assert "maggi" in stk["items"][0]["raw_text"]

    conf = LocalIntentParser.parse("बिल पक्का करा")
    assert conf["intent"] == "cart_control"
    assert conf["tool_calls"][0]["tool"] == "tool_confirm_bill"

    rem = LocalIntentParser.parse("2 sugar hatao")
    assert rem["intent"] == "cart_control"
    assert rem["tool_calls"][0]["tool"] == "tool_remove_cart_item"
    assert rem["tool_calls"][0]["params"]["quantity"] == Decimal("2")

    maal = LocalIntentParser.parse("२० पैकेट मैगी आया रेट १२ रुपये")
    assert maal["intent"] == "maal_aaya"
    assert maal["rate"] == Decimal("12.00")
    assert maal["items"][0]["quantity"] == Decimal("20")
    assert maal["items"][0]["unit"] == "packet"

    nahi = LocalIntentParser.parse("Lost sale 2 packets surf excel out of stock")
    assert nahi["intent"] == "nahi_tha"
    assert nahi["items"][0]["quantity"] == Decimal("2")
    assert nahi["items"][0]["unit"] == "packet"


def test_ai_orchestration_fallback_delegates_to_local_parser():
    res = AIOrchestrationService._fallback_parser("Priya paid 200 towards khata")
    assert res["intent"] == "record_payment"
    assert res["customer_name"] == "Priya"
    assert res["amount"] == Decimal("200.00")
