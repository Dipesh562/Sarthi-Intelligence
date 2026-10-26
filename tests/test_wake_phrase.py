import pytest
from app.services.confirm_parser import strip_wake_phrase, process_incoming_confirmation

def test_wake_phrase_stripping():
    # Standard prefix + alias
    rem, had_wake = strip_wake_phrase("hey chotu sugar batao")
    assert had_wake is True
    assert rem == "sugar batao"

    # Single-word exact alias
    rem, had_wake = strip_wake_phrase("chotu stock kitna hai")
    assert had_wake is True
    assert rem == "stock kitna hai"

    # Alias consumed completely
    rem, had_wake = strip_wake_phrase("choto")
    assert had_wake is True
    assert rem == ""

    # Devanagari alias
    rem, had_wake = strip_wake_phrase("छोटू sale batao")
    assert had_wake is True
    assert rem == "sale batao"

def test_negative_and_contradictory_cases():
    # Negative case: "chota packet do" should NOT wake
    rem, had_wake = strip_wake_phrase("chota packet do")
    assert had_wake is False
    assert rem is None

    # Fixed contradictory case: "chot batao" is not a valid wake word
    rem, had_wake = strip_wake_phrase("chot batao")
    assert had_wake is False
    assert rem is None

    # Non-wake query
    rem, had_wake = strip_wake_phrase("sugar ka stock batao")
    assert had_wake is False
    assert rem is None

def test_punctuation_stripping_in_wake():
    # Punctuation with comma and exclamation
    rem, had_wake = strip_wake_phrase("hey chotu, haan!")
    assert had_wake is True
    assert rem == "haan"

    # Devanagari danda
    rem, had_wake = strip_wake_phrase("छोटू। haan")
    assert had_wake is True
    assert rem == "haan"

def test_wake_pre_stripping_with_confirm_intent():
    # "hey chotu haan" should parse as yes with had_wake=True for high-risk
    intent, had_wake = process_incoming_confirmation("hey chotu haan")
    assert intent == "yes"
    assert had_wake is True

    # "haan" without wake
    intent, had_wake = process_incoming_confirmation("haan")
    assert intent == "yes"
    assert had_wake is False

    # "hey chotu cancel karo"
    intent, had_wake = process_incoming_confirmation("hey chotu cancel karo")
    assert intent == "no"
    assert had_wake is True

    # "hey chotu ok sugar batao"
    intent, had_wake = process_incoming_confirmation("hey chotu ok sugar batao")
    assert intent == "new_command"
    assert had_wake is True
