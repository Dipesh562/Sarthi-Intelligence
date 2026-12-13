from __future__ import annotations

import re
import unicodedata
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, Optional, Tuple

DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

# Devanagari & Romanized Hindi/Marathi/English numeric words -> string decimal
CARDINAL_WORDS: Dict[str, Decimal] = {
    "zero": Decimal("0"), "shunya": Decimal("0"), "शून्य": Decimal("0"),
    "ek": Decimal("1"), "one": Decimal("1"), "एक": Decimal("1"),
    "do": Decimal("2"), "don": Decimal("2"), "two": Decimal("2"), "दो": Decimal("2"), "दोन": Decimal("2"), "दोनही": Decimal("2"),
    "teen": Decimal("3"), "tin": Decimal("3"), "three": Decimal("3"), "तीन": Decimal("3"),
    "char": Decimal("4"), "chaar": Decimal("4"), "four": Decimal("4"), "चार": Decimal("4"),
    "paanch": Decimal("5"), "panch": Decimal("5"), "paach": Decimal("5"), "five": Decimal("5"), "पांच": Decimal("5"), "पाँच": Decimal("5"), "पाच": Decimal("5"),
    "chhe": Decimal("6"), "chhah": Decimal("6"), "saha": Decimal("6"), "six": Decimal("6"), "छह": Decimal("6"), "छः": Decimal("6"), "सहा": Decimal("6"),
    "saat": Decimal("7"), "sat": Decimal("7"), "seven": Decimal("7"), "सात": Decimal("7"),
    "aath": Decimal("8"), "ath": Decimal("8"), "eight": Decimal("8"), "आठ": Decimal("8"),
    "nau": Decimal("9"), "nauu": Decimal("9"), "nऊ": Decimal("9"), "nine": Decimal("9"), "नौ": Decimal("9"), "नऊ": Decimal("9"),
    "das": Decimal("10"), "daha": Decimal("10"), "ten": Decimal("10"), "दस": Decimal("10"), "दहा": Decimal("10"),
    "gyarah": Decimal("11"), "akra": Decimal("11"), "eleven": Decimal("11"), "ग्यारह": Decimal("11"), "अकरा": Decimal("11"),
    "barah": Decimal("12"), "bara": Decimal("12"), "twelve": Decimal("12"), "बारह": Decimal("12"), "बारा": Decimal("12"),
    "pandrah": Decimal("15"), "pandra": Decimal("15"), "fifteen": Decimal("15"), "पंद्रह": Decimal("15"), "पंधरा": Decimal("15"),
    "bees": Decimal("20"), "vis": Decimal("20"), "twenty": Decimal("20"), "बीस": Decimal("20"), "वीस": Decimal("20"),
    "pachis": Decimal("25"), "pachees": Decimal("25"), "panchvis": Decimal("25"), "पच्चीस": Decimal("25"),
    "tees": Decimal("30"), "tis": Decimal("30"), "thirty": Decimal("30"), "तीस": Decimal("30"),
    "chalis": Decimal("40"), "chaalees": Decimal("40"), "forty": Decimal("40"), "चालीस": Decimal("40"), "चाळीस": Decimal("40"),
    "pachaas": Decimal("50"), "pannas": Decimal("50"), "fifty": Decimal("50"), "पचास": Decimal("50"), "पन्नास": Decimal("50"),
    "sau": Decimal("100"), "shambhar": Decimal("100"), "hundred": Decimal("100"), "सौ": Decimal("100"), "शंभर": Decimal("100"),
}

FRACTION_WORDS: Dict[str, Decimal] = {
    "paav": Decimal("0.25"), "pav": Decimal("0.25"), "pao": Decimal("0.25"), "quarter": Decimal("0.25"), "पाव": Decimal("0.25"),
    "ardha": Decimal("0.5"), "ardhi": Decimal("0.5"), "aadha": Decimal("0.5"), "aadhe": Decimal("0.5"), "adha": Decimal("0.5"), "half": Decimal("0.5"),
    "आधा": Decimal("0.5"), "आधे": Decimal("0.5"), "अर्धा": Decimal("0.5"), "अर्धी": Decimal("0.5"), "अर्धे": Decimal("0.5"),
    "pauna": Decimal("0.75"), "paun": Decimal("0.75"), "paune": Decimal("0.75"), "पौना": Decimal("0.75"), "पौने": Decimal("0.75"), "पाऊण": Decimal("0.75"),
    "savva": Decimal("1.25"), "sava": Decimal("1.25"), "sawa": Decimal("1.25"), "सवा": Decimal("1.25"), "सव्वा": Decimal("1.25"),
    "dedh": Decimal("1.5"), "deed": Decimal("1.5"), "डेढ": Decimal("1.5"), "डेढ़": Decimal("1.5"), "दीड": Decimal("1.5"),
    "dhai": Decimal("2.5"), "adeech": Decimal("2.5"), "adich": Decimal("2.5"), "ढाई": Decimal("2.5"), "अडीच": Decimal("2.5"),
}

SADHE_WORDS = frozenset({"sadhe", "sade", "sadha", "साडे", "साढ़े", "साढे"})

UNIT_ALIASES: Dict[str, str] = {
    "kilo": "kg", "kilogram": "kg", "kilograms": "kg", "kg": "kg", "kgs": "kg",
    "किलो": "kg", "किलोग्राम": "kg", "किग्रा": "kg",
    "gram": "gram", "grams": "gram", "gm": "gram", "gms": "gram", "g": "gram",
    "ग्राम": "gram", "ग्रा": "gram",
    "liter": "litre", "litre": "litre", "liters": "litre", "litres": "litre", "ltr": "litre", "ltrs": "litre", "l": "litre",
    "लीटर": "litre", "लिटर": "litre", "ली": "litre",
    "ml": "ml", "milliliter": "ml", "millilitre": "ml", "मिली": "ml", "मिलीलीटर": "ml",
    "packet": "packet", "packets": "packet", "pkt": "packet", "pkts": "packet",
    "pudi": "packet", "pudiya": "packet", "पुडी": "packet", "पुडा": "packet", "पुडे": "packet",
    "पैकेट": "packet", "पाकेट": "packet", "पैक": "packet", "पॅकेट": "packet",
    "piece": "pc", "pieces": "pc", "pc": "pc", "pcs": "pc", "nag": "pc", "नग": "pc", "पीस": "pc",
    "bottle": "bottle", "bottles": "bottle", "botol": "bottle", "botal": "bottle", "बॉतल": "bottle",
    "box": "box", "boxes": "box", "dabba": "box", "बॉक्स": "box", "डब्बा": "box",
    "darjan": "dozen", "dozen": "dozen", "dozens": "dozen", "doz": "dozen", "दर्जन": "dozen", "डझन": "dozen",
}

# Kirana lexicon normalization (Devanagari/regional -> normalized search tokens)
KIRANA_LEXICON: Dict[str, str] = {
    "तेल": "oil", "ऑयल": "oil", "आयल": "oil", "आइल": "oil", "तैल": "oil",
    "नमक": "salt", "मीठ": "salt",
    "दूध": "milk", "दुध": "milk",
    "मक्खन": "butter", "लोणी": "butter",
    "चाय": "tea", "चाई": "tea", "चहा": "tea",
    "कॉफी": "coffee", "कोफी": "coffee", "काफी": "coffee",
    "चीनी": "sugar", "शक्कर": "sugar", "साखर": "sugar", "sakhar": "sugar",
    "दाल": "dal", "डाळ": "dal", "तूर": "toor", "तुवर": "tuvar", "वरण": "varan", "मूग": "moong", "मूंग": "moong",
    "चावल": "rice", "तांदूळ": "rice",
    "कांदा": "onion", "प्याज": "onion",
    "बटाटा": "potato", "आलू": "potato",
    "टमाटर": "tomato", "टोमॅटो": "tomato",
    "मैगी": "maggi", "मॅगी": "maggi", "नूडल्स": "noodles",
    "बिस्कुट": "biscuit", "बिस्किट": "biscuit", "बिस्कीट": "biscuit",
    "साबुन": "soap", "साबू": "soap", "डिटर्जेंट": "detergent", "शैम्पू": "shampoo",
    "क्रीम": "cream", "टूथपेस्ट": "toothpaste", "मैदा": "maida",
    "सूजी": "suji", "रवा": "rava",
    "हल्दी": "haldi", "हळद": "haldi",
    "मिर्च": "mirchi", "मिरची": "mirchi", "हरा": "hari", "हरी": "hari", "हिरवी": "hirvi",
    "लहसुन": "lahsun", "लहसन": "lahsun", "लसूण": "lasun",
    "बासमती": "basmati",
    "बटर": "butter", "मक्खन": "butter",
    "धनिया": "dhania", "धणे": "dhania",
    "जीरा": "jeera", "जिरे": "jeera",
    "आटा": "aata", "अटा": "aata", "आटे": "aata", "कणिक": "aata",
    "फॉर्चून": "fortune", "फोर्चून": "fortune", "फार्चून": "fortune", "फार्च्यून": "fortune", "फॉर्चन": "fortune", "फॉर्च्युन": "fortune", "फॉर्च्यून": "fortune",
    "अमूल": "amul",
    "आशीर्वाद": "ashirvaad", "अशिर्वाद": "ashirvaad", "आशिरवाद": "ashirvaad",
    "टाटा": "tata", "नेस्काफे": "nescafe", "नेस्कफे": "nescafe",
    "रेड": "red", "लेबल": "label", "ब्रूकबॉन्ड": "brooke bond",
    "सर्फ": "surf", "सरफ": "surf", "एक्सेल": "excel",
    "सफोला": "saffola", "सेफोला": "saffola",
    "पतंजलि": "patanjali", "पतंजली": "patanjali",
    "लक्स": "lux", "लाइफबॉय": "lifebuoy", "डेटॉल": "dettol",
    "कोलगेट": "colgate", "पेप्सोडेंट": "pepsodent",
    "हेड": "head", "शोल्डर": "shoulder",
    "पार्ले": "parle", "पारले": "parle", "पारलेजी": "parle g",
    "ब्रिटानिया": "britannia", "डाबर": "dabur",
    "आणि": "aur", "ani": "aur",
}

ALL_NUMBER_WORDS: Dict[str, Decimal] = {**CARDINAL_WORDS, **FRACTION_WORDS}


def normalize_devanagari_digits(text: str) -> str:
    """Convert Devanagari numerals (०-९) to ASCII digits."""
    if not text:
        return ""
    return unicodedata.normalize("NFC", text).translate(DEVANAGARI_DIGITS)


def _format_decimal_token(val: Decimal) -> str:
    s = format(val.normalize(), "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s or "0"


def _apply_compound_sadhe(tokens: list[str]) -> list[str]:
    """Replace `sadhe <N>` / `साडे <N>` pairs into `<N + 0.5>` Decimal tokens."""
    out: list[str] = []
    i = 0
    while i < len(tokens):
        tok_low = tokens[i].lower()
        if tok_low in SADHE_WORDS and i + 1 < len(tokens):
            nxt = tokens[i + 1].lower()
            nxt_num: Optional[Decimal] = None
            if nxt in CARDINAL_WORDS:
                nxt_num = CARDINAL_WORDS[nxt]
            else:
                try:
                    nxt_num = Decimal(nxt)
                except InvalidOperation:
                    nxt_num = None
            if nxt_num is not None:
                out.append(_format_decimal_token(nxt_num + Decimal("0.5")))
                i += 2
                continue
        out.append(tokens[i])
        i += 1
    return out


def normalize_unit(unit_raw: Optional[str]) -> str:
    """Normalize a unit string into canonical unit name."""
    if not unit_raw:
        return "pc"
    cleaned = unicodedata.normalize("NFC", unit_raw).strip().lower()
    return UNIT_ALIASES.get(cleaned, cleaned or "pc")


def normalize_multilingual(text: str) -> str:
    """
    Normalize a kirana utterance/query containing Devanagari digits, Hindi/Marathi cardinals,
    spoken fractions (paav/ardha/pauna/savva/dedh/dhai/sadhe), and regional unit aliases.
    """
    if not text:
        return ""

    ascii_text = normalize_devanagari_digits(text)
    raw_words = ascii_text.strip().split()
    pre_tokens = [re.sub(r"^[।,!?.\-\s]+|[।,!?.\-\s]+$", "", w) for w in raw_words]
    pre_tokens = [w for w in pre_tokens if w]
    pre_tokens = _apply_compound_sadhe(pre_tokens)

    normalized_tokens: list[str] = []
    for tok in pre_tokens:
        low = tok.lower()
        if low in ALL_NUMBER_WORDS:
            normalized_tokens.append(_format_decimal_token(ALL_NUMBER_WORDS[low]))
            continue
        if low in UNIT_ALIASES:
            normalized_tokens.append(UNIT_ALIASES[low])
            continue
        if tok in KIRANA_LEXICON:
            normalized_tokens.append(KIRANA_LEXICON[tok])
            continue
        if low in KIRANA_LEXICON:
            normalized_tokens.append(KIRANA_LEXICON[low])
            continue

        # Numeric with attached unit like "500g" / "1.5kg" / "2L"
        m_num_unit = re.match(r"^(\d+(?:\.\d+)?)([a-zA-Z\u0900-\u097F]+)$", tok)
        if m_num_unit:
            num_part, unit_part = m_num_unit.group(1), m_num_unit.group(2)
            mapped_unit = UNIT_ALIASES.get(unit_part.lower()) or KIRANA_LEXICON.get(unit_part.lower()) or unit_part.lower()
            normalized_tokens.append(f"{num_part} {mapped_unit}")
            continue

        try:
            from unidecode import unidecode
            trans = unidecode(tok).lower()
            trans = re.sub(r"[^a-z0-9.]", "", trans).strip(".")
            normalized_tokens.append(trans if trans else low)
        except ImportError:
            normalized_tokens.append(low)

    joined = " ".join(normalized_tokens)
    joined = re.sub(r"[^\w\s.]", " ", joined)
    return re.sub(r"\s+", " ", joined).strip()


def extract_qty_and_unit(
    chunk: str,
    *,
    default_qty: Decimal = Decimal("1"),
    expand_dozen: bool = True,
) -> Dict[str, Any]:
    """
    Parse leading/embedded quantity and canonical unit from an item phrase in pure Decimal.
    Examples:
      'paav kilo sugar' -> {'quantity': Decimal('0.25'), 'unit': 'kg', 'item_text': 'sugar'}
      '1 darjan kele'   -> {'quantity': Decimal('12'), 'unit': 'pc', 'item_text': 'kele'}
    """
    norm = normalize_multilingual(chunk)
    if not norm:
        return {"quantity": default_qty, "unit": "pc", "item_text": ""}

    unit_keys = sorted(set(UNIT_ALIASES.values()) | set(UNIT_ALIASES.keys()), key=len, reverse=True)
    unit_pat = "|".join(re.escape(u) for u in unit_keys)

    m = re.match(rf"^(\d+(?:\.\d+)?)\s*(?:({unit_pat})\b\s*)?(.*)$", norm, re.IGNORECASE)
    if not m:
        return {"quantity": default_qty, "unit": "pc", "item_text": norm}

    try:
        qty = Decimal(m.group(1))
    except InvalidOperation:
        qty = default_qty

    raw_unit = m.group(2)
    item_text = (m.group(3) or "").strip()

    # Check if unit was spoken after item text e.g. "1 nirma packet" when no leading unit was given
    if not raw_unit and item_text:
        tokens = item_text.split()
        if tokens and tokens[-1].lower() in UNIT_ALIASES and len(tokens) > 1:
            raw_unit = tokens[-1]
            item_text = " ".join(tokens[:-1]).strip()

    unit = normalize_unit(raw_unit) if raw_unit else "pc"

    if expand_dozen and unit == "dozen":
        qty = qty * Decimal("12")
        unit = "pc"

    return {
        "quantity": qty,
        "unit": unit,
        "item_text": item_text,
    }
