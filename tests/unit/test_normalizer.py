from __future__ import annotations

import ast
from decimal import Decimal
from pathlib import Path

from app.services.normalizer import (
    extract_qty_and_unit,
    normalize_devanagari_digits,
    normalize_multilingual,
    normalize_unit,
)


def test_no_float_in_normalizer():
    src = Path("app/services/normalizer.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    float_calls = [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "float"
    ]
    assert float_calls == []


def test_devanagari_digits_and_cardinals():
    assert normalize_devanagari_digits("२.५ किलो") == "2.5 किलो"
    assert normalize_multilingual("२ किलो आटा") == "2 kg aata"
    res = extract_qty_and_unit("तीन पैकेट मॅगी")
    assert res["quantity"] == Decimal("3")
    assert res["unit"] == "packet"
    assert "maggi" in res["item_text"]


def test_hindi_marathi_hinglish_fractions_decimal():
    cases = [
        ("paav kilo sugar", Decimal("0.25"), "kg", "sugar"),
        ("ardha kilo sakhar", Decimal("0.5"), "kg", "sugar"),
        ("aadha liter doodh", Decimal("0.5"), "litre", "doodh"),
        ("pauna kilo tamatar", Decimal("0.75"), "kg", "tamatar"),
        ("savva kilo chawal", Decimal("1.25"), "kg", "chawal"),
        ("dedh kilo batata", Decimal("1.5"), "kg", "batata"),
        ("dhai kilo aalu", Decimal("2.5"), "kg", "aalu"),
        ("sadhe teen kilo dal", Decimal("3.5"), "kg", "dal"),
        ("अर्धा किलो साखर", Decimal("0.5"), "kg", "sugar"),
        ("दीड किलो कांदा", Decimal("1.5"), "kg", "onion"),
        ("अडीच किलो बटाटा", Decimal("2.5"), "kg", "potato"),
        ("साडे चार लिटर तेल", Decimal("4.5"), "litre", "oil"),
    ]
    for phrase, exp_qty, exp_unit, exp_kw in cases:
        parsed = extract_qty_and_unit(phrase)
        assert isinstance(parsed["quantity"], Decimal)
        assert parsed["quantity"] == exp_qty, f"Mismatch on {phrase}: {parsed}"
        assert parsed["unit"] == exp_unit, f"Unit mismatch on {phrase}: {parsed}"
        assert exp_kw in parsed["item_text"], f"Item mismatch on {phrase}: {parsed}"


def test_unit_aliases_and_dozen_expansion():
    assert normalize_unit("pudi") == "packet"
    assert normalize_unit("लिटर") == "litre"
    assert normalize_unit("kilo") == "kg"
    assert normalize_unit("gms") == "gram"

    res_darjan = extract_qty_and_unit("1 darjan kele")
    assert res_darjan["quantity"] == Decimal("12")
    assert res_darjan["unit"] == "pc"
    assert res_darjan["item_text"] == "kele"

    res_pudi = extract_qty_and_unit("do pudi chai")
    assert res_pudi["quantity"] == Decimal("2")
    assert res_pudi["unit"] == "packet"
