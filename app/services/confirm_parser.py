import json
import re
import unicodedata
from pathlib import Path
from typing import Tuple, Optional

# Load shared confirm word lists
_WORDS_PATH = Path(__file__).resolve().parent.parent.parent / "static" / "data" / "confirm_words.json"
if not _WORDS_PATH.exists():
    # Fallback path if run from within app or subfolder
    _WORDS_PATH = Path("static/data/confirm_words.json")

with open(_WORDS_PATH, "r", encoding="utf-8") as f:
    _WORDS_CFG = json.load(f)

YES_TOKENS = frozenset(_WORDS_CFG.get("yes_tokens", []))
NO_TOKENS = frozenset(_WORDS_CFG.get("no_tokens", []))
FILLER_TOKENS = frozenset(_WORDS_CFG.get("filler_tokens", []))
YES_PHRASES = frozenset(_WORDS_CFG.get("yes_phrases", []))
NO_PHRASES = frozenset(_WORDS_CFG.get("no_phrases", []))

# Load shared wake aliases
_WAKE_PATH = Path(__file__).resolve().parent.parent.parent / "static" / "data" / "wake_aliases.json"
if not _WAKE_PATH.exists():
    _WAKE_PATH = Path("static/data/wake_aliases.json")

with open(_WAKE_PATH, "r", encoding="utf-8") as f:
    _WAKE_CFG = json.load(f)

EXACT_SINGLE_ALIASES = frozenset(_WAKE_CFG.get("exact_single_aliases", []))
WAKE_PREFIXES = frozenset(_WAKE_CFG.get("wake_prefixes", []))

def preprocess_text(text: str) -> str:
    """NFC normalizes, lowercases, and strips punctuation (including Devanagari danda)."""
    if not text:
        return ""
    text = unicodedata.normalize('NFC', text).lower().strip()
    # Strip ASCII punctuation and Devanagari danda/double-danda/zwj
    text = re.sub(r'[।॥\u200d!?,.\-\'"`;:]', ' ', text)
    return re.sub(r'\s+', ' ', text).strip()

def _levenshtein_distance(s1: str, s2: str) -> int:
    """Simple edit distance for fuzzy matching 2-token prefixes."""
    if len(s1) < len(s2):
        return _levenshtein_distance(s2, s1)
    if len(s2) == 0:
        return len(s1)

    previous_row = range(len(s2) + 1)
    for i, c1 in enumerate(s1):
        current_row = [i + 1]
        for j, c2 in enumerate(s2):
            insertions = previous_row[j + 1] + 1
            deletions = current_row[j] + 1
            substitutions = previous_row[j] + (c1 != c2)
            current_row.append(min(insertions, deletions, substitutions))
        previous_row = current_row
    return previous_row[-1]

def strip_wake_phrase(raw_text: str) -> Tuple[Optional[str], bool]:
    """
    Strips wake phrase from the beginning of raw_text.
    Returns:
        (remainder_text, had_wake)
        If not a wake utterance, returns (None, False).
        If wake utterance with nothing following, returns ("", True).
    """
    if not raw_text:
        return None, False

    clean = preprocess_text(raw_text)
    tokens = clean.split()
    if not tokens:
        return None, False

    first = tokens[0]

    # Rule A: Single-word alias (must be an EXACT match from alias list)
    if first in EXACT_SINGLE_ALIASES:
        remainder = " ".join(tokens[1:]).strip()
        return remainder, True

    # Rule B: Two-token prefix forms ("hey chotu", "ok chotu", "hello chotu")
    if len(tokens) >= 2 and first in WAKE_PREFIXES:
        second = tokens[1]
        # Exact alias or edit distance <= 1 from 'chotu'
        if second in EXACT_SINGLE_ALIASES or _levenshtein_distance(second, 'chotu') <= 1:
            remainder = " ".join(tokens[2:]).strip()
            return remainder, True

    # Not a wake utterance (e.g. "chota packet do" -> "chota" is not in EXACT_SINGLE_ALIASES)
    return None, False

def parse_confirm_intent(raw_text: str) -> str:
    """
    Parses confirmation intent strictly.
    Returns: 'yes' | 'no' | 'mixed' | 'new_command'
    """
    text = preprocess_text(raw_text)
    if not text:
        return 'new_command'

    # Step 1: Whitelisted full phrases (exact post-preprocess match)
    if text in YES_PHRASES:
        return 'yes'
    if text in NO_PHRASES:
        return 'no'

    # Step 2: Tokenize and strip fillers
    tokens = text.split()
    remaining = [t for t in tokens if t not in FILLER_TOKENS]
    if not remaining:
        return 'new_command'

    # Step 3: Check composition of remaining tokens
    has_yes = any(t in YES_TOKENS for t in remaining)
    has_no = any(t in NO_TOKENS for t in remaining)

    if has_yes and has_no:
        return 'mixed'

    if all(t in YES_TOKENS for t in remaining):
        return 'yes'

    if all(t in NO_TOKENS for t in remaining):
        return 'no'

    # Any unknown token (e.g. "sugar", "sale", "batao") classifies as new_command
    return 'new_command'

def process_incoming_confirmation(raw_text: str) -> Tuple[str, bool]:
    """
    Strips wake phrase before intent parsing.
    Returns (intent, had_wake).
    """
    stripped_text, had_wake = strip_wake_phrase(raw_text)
    effective_text = stripped_text if had_wake else raw_text
    intent = parse_confirm_intent(effective_text)
    return intent, had_wake
