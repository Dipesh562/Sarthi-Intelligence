from collections import Counter
from pathlib import Path
import yaml

GOLDEN_PATH = Path(__file__).resolve().parents[2] / "eval" / "voice_golden.yaml"

VALID_LANGUAGES = {"hi", "mr", "en", "hinglish"}
VALID_CATEGORIES = {
    "numerals",
    "fractions",
    "category_ambiguous",
    "noise_corrupted",
    "khata_and_payment",
    "stock_and_ops",
}
VALID_INTENTS = {
    "create_bill",
    "record_payment",
    "check_stock",
    "business_query",
    "maal_aaya",
    "nahi_tha",
    "cart_control",
}
VALID_MATCH_STATUSES = {"matched", "ambiguous", "not_applicable"}


def test_voice_golden_dataset_schema_and_coverage():
    assert GOLDEN_PATH.exists(), f"Missing golden dataset at {GOLDEN_PATH}"
    data = yaml.safe_load(GOLDEN_PATH.read_text(encoding="utf-8"))
    assert isinstance(data, dict) and "utterances" in data

    utterances = data["utterances"]
    assert len(utterances) >= 150, f"Expected >=150 utterances, found {len(utterances)}"

    ids = set()
    lang_counts = Counter()
    cat_counts = Counter()

    for idx, entry in enumerate(utterances):
        for req in (
            "id",
            "utterance",
            "language",
            "category",
            "noise_level",
            "expected_intent",
            "expected_payment_status",
            "expected_customer",
            "expected_match_status",
            "expected_items",
        ):
            assert req in entry, f"Entry #{idx} missing field '{req}'"

        uid = entry["id"]
        assert uid not in ids, f"Duplicate utterance id: {uid}"
        ids.add(uid)

        assert isinstance(entry["utterance"], str) and entry["utterance"].strip()
        assert entry["language"] in VALID_LANGUAGES, f"{uid}: invalid language {entry['language']}"
        assert entry["category"] in VALID_CATEGORIES, f"{uid}: invalid category {entry['category']}"
        assert entry["expected_intent"] in VALID_INTENTS, f"{uid}: invalid intent {entry['expected_intent']}"
        assert entry["expected_match_status"] in VALID_MATCH_STATUSES

        lang_counts[entry["language"]] += 1
        cat_counts[entry["category"]] += 1

        assert isinstance(entry["expected_items"], list)
        for item in entry["expected_items"]:
            assert isinstance(item["product_hint"], str) and item["product_hint"].strip()
            assert float(item["qty"]) > 0
            assert isinstance(item["unit"], str) and item["unit"].strip()
            assert item["expected_match_status"] in {"matched", "ambiguous"}
            if item["expected_match_status"] == "matched":
                assert 1 <= int(item["expected_product_id"]) <= 22

    # Ensure balanced coverage across all 4 languages and all 6 categories
    for lang in VALID_LANGUAGES:
        assert lang_counts[lang] >= 25, f"Insufficient cases for language '{lang}': {lang_counts[lang]}"
    for cat in VALID_CATEGORIES:
        assert cat_counts[cat] >= 20, f"Insufficient cases for category '{cat}': {cat_counts[cat]}"

