import pytest
import json
from pathlib import Path
from app.services.confirm_parser import parse_confirm_intent, preprocess_text

def test_confirm_cases_from_json():
    """Runs all shared test vectors from confirm_cases.json."""
    json_path = Path(__file__).resolve().parent.parent / "static" / "data" / "confirm_cases.json"
    with open(json_path, "r", encoding="utf-8") as f:
        cases = json.load(f)["test_cases"]

    for tc in cases:
        inp = tc["input"]
        exp = tc["expected"]
        actual = parse_confirm_intent(inp)
        assert actual == exp, f"Failed for input '{inp}': expected '{exp}', got '{actual}'"

def test_regression_confirm_cases():
    # Strict parser tests:
    assert parse_confirm_intent("ok sugar batao") == "new_command"
    assert parse_confirm_intent("haan sale batao") == "new_command"
    assert parse_confirm_intent("haan theek") == "yes"
    assert parse_confirm_intent("haan karo") == "yes"
    assert parse_confirm_intent("haan kar do") == "yes"
    assert parse_confirm_intent("cancel karo") == "no"
    assert parse_confirm_intent("haan nahi") == "mixed"
    assert parse_confirm_intent("yes cancel") == "mixed"
    assert parse_confirm_intent("sugar ka stock 40 kar do") == "new_command"
    assert parse_confirm_intent("Ramesh ka khata batao") == "new_command"
    assert parse_confirm_intent("achha") == "new_command"
    assert parse_confirm_intent("done") == "new_command"
    assert parse_confirm_intent("") == "new_command"

    # Marathi
    assert parse_confirm_intent("kara") == "yes"
    assert parse_confirm_intent("hoy kara") == "yes"
    assert parse_confirm_intent("nako") == "no"
    assert parse_confirm_intent("thamba") == "no"

    # Devanagari with danda
    assert parse_confirm_intent("हाँ।") == "yes"
    assert parse_confirm_intent("हाँ कर दो") == "yes"
    assert parse_confirm_intent("नहीं।") == "no"
    assert parse_confirm_intent("ना मत") == "no"
