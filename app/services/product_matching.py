import logging
import re
import unicodedata
from datetime import datetime, timezone
from decimal import Decimal
from typing import List, Dict, Any, Optional
from rapidfuzz import fuzz
from sqlalchemy.exc import IntegrityError
from config import Config
from app.models import Product, ProductSynonym

logger = logging.getLogger(__name__)

_HINGLISH_SPELLING_MAP = {
    "amool": "amul",
    "taza": "taaza",
    "bruk": "brooke",
    "lebal": "label",
    "cha": "chai",
    "chaha": "chai",
    "dara": "dhara",
    "musturd": "mustard",
    "mung": "moong",
    "yeloo": "yellow",
    "tuvar": "toor",
    "daal": "dal",
    "noodels": "noodles",
    "magi": "maggi",
    "bismati": "basmati",
    "chaval": "chawal",
    "atta": "aata",
    "phaarcyuun": "fortune",
    "phorchun": "fortune",
    "forchun": "fortune",
}

_UNIT_TRAILING_WORDS = frozenset({
    "kg", "kilo", "gram", "gm", "litre", "liter", "ml", "packet", "pkt", "pc", "piece", "box", "bottle", "dozen"
})


def _clean_hinglish_variants(text: str) -> str:
    if not text:
        return ""
    words = []
    for tok in re.split(r"\s+", text.lower().strip()):
        if not tok:
            continue
        words.append(_HINGLISH_SPELLING_MAP.get(tok, tok))
    return " ".join(words)


def _strip_trailing_unit_words(text: str) -> str:
    words = text.split()
    while len(words) > 1 and words[-1].lower() in _UNIT_TRAILING_WORDS:
        words.pop()
    return " ".join(words)

# ─────────────────────────────────────────────────────────────────────────────
# Hindi / Marathi / Devanagari → English mapping for kirana store words.
# Covers: brand names, product types, units, and Marathi/Hindi spoken numbers.
# ─────────────────────────────────────────────────────────────────────────────
DEVANAGARI_KIRANA_MAP = {
    # Generic product types
    'तेल': 'oil', 'ऑयल': 'oil', 'आयल': 'oil', 'आइल': 'oil', 'तैल': 'oil',
    'नमक': 'salt', 'मीठ': 'salt',
    'आटा': 'atta', 'अटा': 'atta', 'आटे': 'atta',
    'दूध': 'milk', 'दुध': 'milk',
    'मक्खन': 'butter', 'लोणी': 'butter',
    'चाय': 'tea', 'चाई': 'tea', 'चहा': 'tea',
    'कॉफी': 'coffee', 'कोफी': 'coffee', 'काफी': 'coffee',
    'चीनी': 'sugar', 'शक्कर': 'sugar', 'साखर': 'sugar',
    'दाल': 'dal',
    'चावल': 'rice', 'तांदूळ': 'rice',
    'बिस्कुट': 'biscuit', 'बिस्किट': 'biscuit',
    'साबुन': 'soap', 'साबू': 'soap',
    'डिटर्जेंट': 'detergent',
    'शैम्पू': 'shampoo',
    'क्रीम': 'cream',
    'टूथपेस्ट': 'toothpaste',
    'मैदा': 'maida',
    'सूजी': 'suji', 'रवा': 'rava',
    'हल्दी': 'haldi turmeric', 'हळद': 'turmeric haldi',
    'मिर्च': 'mirchi chilli', 'मिरची': 'mirchi chilli',
    'धनिया': 'coriander dhania', 'धणे': 'coriander dhania',
    'जीरा': 'jeera cumin', 'जिरे': 'jeera cumin',

    # Common brand names in Devanagari (Hindi & Marathi spellings)
    'फॉर्चून': 'fortune', 'फोर्चून': 'fortune', 'फार्चून': 'fortune', 'फॉर्चन': 'fortune', 'फॉर्च्युन': 'fortune', 'फॉर्च्यून': 'fortune',
    'अमूल': 'amul',
    'आशीर्वाद': 'ashirvaad', 'अशिर्वाद': 'ashirvaad', 'आशिरवाद': 'ashirvaad',
    'टाटा': 'tata',
    'नेस्काफे': 'nescafe', 'नेस्कफे': 'nescafe',
    'रेड': 'red',
    'लेबल': 'label',
    'ब्रूकबॉन्ड': 'brooke bond',
    'सर्फ': 'surf', 'सरफ': 'surf',
    'एक्सेल': 'excel', 'एक्सेल': 'excel',
    'सफोला': 'saffola', 'सेफोला': 'saffola',
    'पतंजलि': 'patanjali', 'पतंजली': 'patanjali',
    'लक्स': 'lux',
    'लाइफबॉय': 'lifebuoy',
    'डेटॉल': 'dettol',
    'कोलगेट': 'colgate',
    'पेप्सोडेंट': 'pepsodent',
    'हेड': 'head', 'शोल्डर': 'shoulder',
    'पार्ले': 'parle', 'पारले': 'parle', 'पारलेजी': 'parle-g',
    'ब्रिटानिया': 'britannia',
    'डाबर': 'dabur',

    # Units
    'पैकेट': 'packet', 'पाकेट': 'packet', 'पैक': 'packet', 'पॅकेट': 'packet', 'पुडा': 'packet', 'पुडे': 'packet',
    'किलो': 'kg', 'किलोग्राम': 'kg', 'किग्रा': 'kg',
    'लीटर': 'litre', 'लिटर': 'litre', 'ली': 'litre',
    'ग्राम': 'gram', 'ग्रा': 'gram', 'ग्': 'gram',
    'मिली': 'ml', 'मिलीलीटर': 'ml',
    'डजन': 'dozen', 'दर्जन': 'dozen',
    'बॉक्स': 'box',

    # Devanagari Digits & Spoken Hindi/Marathi Numbers
    '०': '0', '१': '1', '२': '2', '३': '3', '४': '4', '५': '5', '६': '6', '७': '7', '८': '8', '९': '9',
    'एक': '1', 'वन': '1',
    'दो': '2', 'टू': '2', 'दोन': '2', 'दोनही': '2',
    'तीन': '3', 'थ्री': '3',
    'चार': '4',
    'पांच': '5', 'पाँच': '5', 'पाच': '5',
    'छह': '6', 'छः': '6', 'सहा': '6',
    'सात': '7',
    'आठ': '8',
    'नौ': '9', 'नऊ': '9',
    'दस': '10', 'दहा': '10',
    'आधा': '0.5', 'आधे': '0.5', 'अर्धा': '0.5', 'अर्धी': '0.5', 'अर्धे': '0.5',
    'पाऊण': '0.75', 'डेढ': '1.5', 'डेढ़': '1.5', 'दीड': '1.5', 'अडीच': '2.5',
}

# Normalize map keys to NFC
DEVANAGARI_KIRANA_MAP = {unicodedata.normalize('NFC', k): v for k, v in DEVANAGARI_KIRANA_MAP.items()}

ROMANIZED_NUMBER_MAP = {
    'ek': '1', 'do': '2', 'don': '2', 'dont': '2', 'teen': '3', 'char': '4', 'chaar': '4',
    'paanch': '5', 'panch': '5', 'paach': '5', 'chhah': '6', 'chhe': '6', 'saha': '6',
    'saat': '7', 'aath': '8', 'nau': '9', 'nauu': '9', 'das': '10', 'daha': '10',
    'aadha': '0.5', 'aadhe': '0.5', 'ardha': '0.5', 'dedh': '1.5', 'deed': '1.5', 'dhai': '2.5', 'adeech': '2.5',
}


def _normalize_multilingual(text: str) -> str:
    """
    Normalize a product query that may contain Devanagari (Hindi/Marathi), Hinglish, or English.
    Delegates to canonical normalizer in app/services/normalizer.py.
    """
    from app.services.normalizer import normalize_multilingual
    return normalize_multilingual(text)


class ProductMatchingEngine:
    @staticmethod
    def _get_product_sale_counts(store_id: int) -> Dict[int, float]:
        """
        Retrieves total quantity sold for each product in the store from TransactionItem.
        """
        try:
            from app.models import Transaction, TransactionItem
            from app.extensions import db
            from sqlalchemy import func

            results = db.session.query(
                TransactionItem.product_id,
                func.sum(TransactionItem.quantity)
            ).join(
                Transaction, Transaction.txn_id == TransactionItem.txn_id
            ).filter(
                Transaction.store_id == store_id
            ).group_by(
                TransactionItem.product_id
            ).all()

            from app.utils.decimal_math import to_qty
            return {r[0]: to_qty(r[1] or 0) for r in results}
        except Exception as e:
            logger.warning("ProductMatchingEngine sale count query notice: %s", e)
            return {}

    @staticmethod
    def _get_customer_product_counts(store_id: int, customer_id: Optional[int]) -> Dict[int, Decimal]:
        """Retrieves historical purchase quantities by customer_id scoped strictly to store_id."""
        if not customer_id:
            return {}
        try:
            from app.models import Transaction, TransactionItem
            from app.extensions import db
            from sqlalchemy import func
            from app.utils.decimal_math import to_qty

            rows = db.session.query(
                TransactionItem.product_id,
                func.sum(TransactionItem.quantity),
            ).join(
                Transaction, Transaction.txn_id == TransactionItem.txn_id
            ).filter(
                Transaction.store_id == store_id,
                Transaction.customer_id == customer_id,
            ).group_by(TransactionItem.product_id).all()
            return {r[0]: to_qty(r[1] or 0) for r in rows}
        except Exception as e:
            logger.warning("ProductMatchingEngine customer affinity notice: %s", e)
            return {}

    @staticmethod
    def record_merchant_correction(store_id: int, spoken_text: str, product_id: int) -> ProductSynonym:
        """
        Learns a merchant synonym mapping from user feedback (Component 5).
        Increments evidence_count if mapping already exists (handling concurrent IntegrityError),
        and promotes auto-learned synonyms to Stage-1 direct match once evidence_count >= 2.
        """
        from app.extensions import db

        term = _normalize_multilingual(spoken_text) if spoken_text else ""
        if not term:
            term = (spoken_text or "").strip().lower()
        term = term.strip().lower()

        if not term:
            return None

        synonym = ProductSynonym.query.filter_by(
            store_id=store_id,
            term=term,
            maps_to_product_id=product_id,
        ).first()

        if synonym:
            synonym.evidence_count = (synonym.evidence_count or 1) + 1
            synonym.last_confirmed_at = datetime.now(timezone.utc)
            db.session.commit()
            return synonym

        try:
            synonym = ProductSynonym(
                store_id=store_id,
                term=term,
                maps_to_product_id=product_id,
                evidence_count=1,
                last_confirmed_at=datetime.now(timezone.utc),
                is_auto_learned=True,
            )
            db.session.add(synonym)
            db.session.commit()
            return synonym
        except IntegrityError:
            db.session.rollback()
            existing = ProductSynonym.query.filter_by(
                store_id=store_id,
                term=term,
                maps_to_product_id=product_id,
            ).first()
            if existing:
                existing.evidence_count = (existing.evidence_count or 1) + 1
                existing.last_confirmed_at = datetime.now(timezone.utc)
                db.session.commit()
                return existing
            raise

    @staticmethod
    def match_product(
        store_id: int,
        raw_text: str,
        top_k: int = 3,
        customer_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Multi-stage product matching pipeline (Phase 1 / P1-4):
        - Stage 1: Confirmed synonyms (evidence_count >= 2 or curated) with >= 3 conflict check
        - Stage 2: Calibrated RapidFuzz + Hinglish phonetic normalization + brand/category scoring
        - Stage 4: Context ranking (0.50*Text + 0.30*Velocity + 0.20*CustomerHistory) behind MATCHER_STAGE4_ENABLED
        - Confidence gates: >= 88 (margin >= 10) auto, 65-87 clarify, < 65 not found
        """
        if not raw_text:
            return {"matched": False, "needs_clarification": False, "product": None, "candidates": [], "stage": "unmatched"}

        normalized_query = _normalize_multilingual(raw_text)
        std_normalized = Product.normalize_product_name(raw_text)
        variant_query = _clean_hinglish_variants(normalized_query)
        stripped_query = _strip_trailing_unit_words(variant_query)

        query_candidates = []
        for q in (normalized_query, variant_query, stripped_query, std_normalized, raw_text.lower().strip()):
            if q and q not in query_candidates:
                query_candidates.append(q)

        # ── Stage 1: Check Synonyms Table (promotion rule: evidence_count >= 2 or curated) ──
        probation_boosts: Dict[int, float] = {}
        for q in query_candidates:
            synonyms = ProductSynonym.query.filter(
                (ProductSynonym.store_id == store_id) | (ProductSynonym.store_id.is_(None)),
                ProductSynonym.term.ilike(q),
            ).all()

            if synonyms:
                # Check for conflict: multiple learned synonyms for the same term with evidence_count >= 3
                active_conflicts = [s for s in synonyms if s.maps_to_product_id and (s.evidence_count or 1) >= 3]
                unique_product_ids = {s.maps_to_product_id for s in active_conflicts}

                if len(unique_product_ids) > 1:
                    candidate_products = Product.query.filter(
                        Product.product_id.in_(list(unique_product_ids)),
                        Product.store_id == store_id,
                        Product.is_active == True,
                    ).all()
                    if candidate_products:
                        from app.utils.decimal_math import to_money
                        return {
                            "matched": False,
                            "needs_clarification": True,
                            "confidence": 0.65,
                            "product": None,
                            "stage": "clarify_synonym_conflict",
                            "clarification_question": f"Multiple products learned for term '{raw_text}'. Which one did you mean?",
                            "candidates": [{
                                "product_id": c.product_id,
                                "name": c.name,
                                "unit": c.unit,
                                "price": to_money(c.price),
                                "brand": c.brand,
                            } for c in candidate_products],
                        }

                # Only auto-match synonyms that are curated (is_auto_learned=False) OR promoted (evidence_count >= 2)
                promoted = [
                    s for s in synonyms
                    if s.maps_to_product_id and ((not s.is_auto_learned) or (s.evidence_count or 1) >= 2)
                ]
                promoted.sort(key=lambda s: (s.evidence_count or 1), reverse=True)
                for s in promoted:
                    product = Product.query.filter_by(
                        product_id=s.maps_to_product_id,
                        store_id=store_id,
                        is_active=True,
                    ).first()
                    if product:
                        return {
                            "matched": True,
                            "needs_clarification": False,
                            "confidence": 1.0,
                            "product": product,
                            "candidates": [],
                            "stage": "stage1_synonym",
                        }

                # Probation auto-learned synonym (evidence_count == 1): boost in Stage 2/4 instead of Stage 1 auto-match
                for s in synonyms:
                    if s.maps_to_product_id:
                        probation_boosts[s.maps_to_product_id] = max(probation_boosts.get(s.maps_to_product_id, 0.0), 15.0)

        # Fetch all active products in store and store's promoted synonym aliases
        products = Product.query.filter_by(store_id=store_id, is_active=True).all()
        if not products:
            return {"matched": False, "needs_clarification": False, "product": None, "candidates": [], "stage": "unmatched"}

        all_promoted_syns = ProductSynonym.query.filter(
            (ProductSynonym.store_id == store_id) | (ProductSynonym.store_id.is_(None)),
            ProductSynonym.maps_to_product_id.isnot(None),
        ).all()
        product_aliases: Dict[int, List[str]] = {}
        for syn in all_promoted_syns:
            if (not syn.is_auto_learned) or (syn.evidence_count or 1) >= 2:
                product_aliases.setdefault(syn.maps_to_product_id, []).append(syn.term.lower().strip())

        all_brands = {prod.brand.lower() for prod in products if prod.brand}

        # Stage 2: Calculate text similarity for all products (including cleaned Hinglish + curated aliases)
        raw_scored = []
        active_query = stripped_query or variant_query or normalized_query or std_normalized
        query_words = set(active_query.split()) | set(variant_query.split()) | set(normalized_query.split()) | set(std_normalized.split())

        for p in products:
            p_norm = p.normalized_name
            p_var = _clean_hinglish_variants(p_norm)

            if p_norm in query_candidates or p_var in query_candidates:
                return {
                    "matched": True,
                    "needs_clarification": False,
                    "confidence": 1.0,
                    "product": p,
                    "candidates": [],
                    "stage": "stage2_exact",
                }

            score = max(
                float(fuzz.WRatio(active_query, p_norm)),
                float(fuzz.WRatio(active_query, p_var)),
                float(fuzz.WRatio(std_normalized, p_norm)),
                float(fuzz.token_set_ratio(active_query, p_norm)),
                float(fuzz.token_set_ratio(active_query, p_var)),
            )

            # Compare against promoted aliases for noisy spelling/regional phrasing
            for alias in product_aliases.get(p.product_id, []):
                alias_score = max(
                    float(fuzz.WRatio(active_query, alias)),
                    float(fuzz.token_set_ratio(active_query, alias)),
                )
                if alias == active_query:
                    alias_score = 100.0
                if alias_score > score:
                    score = alias_score

            # Brand & Category boosting/penalty
            if p.brand:
                brand_lower = p.brand.lower()
                brand_norm = _clean_hinglish_variants(_normalize_multilingual(p.brand))
                brand_matched = (
                    brand_lower in active_query
                    or brand_norm in active_query
                    or brand_lower in query_words
                    or brand_norm in query_words
                )
                if brand_matched:
                    score = min(100.0, score + 18.0)
                else:
                    if any(b in query_words for b in all_brands if b != brand_lower):
                        score = max(0.0, score - 30.0)

            if p.category and p.category.lower() in query_words:
                score = min(100.0, score + 8.0)

            score = min(100.0, score + probation_boosts.get(p.product_id, 0.0))
            raw_scored.append((score, p))

        raw_scored.sort(key=lambda x: x[0], reverse=True)

        # ── Stage 3/4: Velocity + Customer History Context Ranking ──
        stage4_enabled = bool(getattr(Config, "MATCHER_STAGE4_ENABLED", True))
        sale_counts = ProductMatchingEngine._get_product_sale_counts(store_id)
        max_sale = max(sale_counts.values(), default=Decimal("0"))
        cust_counts = ProductMatchingEngine._get_customer_product_counts(store_id, customer_id) if stage4_enabled else {}
        max_cust = max(cust_counts.values(), default=Decimal("0"))

        top_raw_score = raw_scored[0][0]
        second_raw_score = raw_scored[1][0] if len(raw_scored) > 1 else 0.0
        fuzzy_gap = top_raw_score - second_raw_score
        apply_context_tiebreak = (fuzzy_gap <= 15.0)

        final_scored = []
        stage_label = "stage2_fuzzy"
        for text_sim, p in raw_scored:
            sold_qty = sale_counts.get(p.product_id, Decimal("0"))
            velocity_score = min(100.0, (int(sold_qty * 1000) / int(max_sale * 1000)) * 100.0) if max_sale > 0 else 0.0
            cust_qty = cust_counts.get(p.product_id, Decimal("0"))
            cust_score = min(100.0, (int(cust_qty * 1000) / int(max_cust * 1000)) * 100.0) if max_cust > 0 else 0.0

            if stage4_enabled and (velocity_score > 0.0 or cust_score > 0.0):
                composite = (0.50 * text_sim) + (0.30 * velocity_score) + (0.20 * cust_score)
                if apply_context_tiebreak:
                    context_boost = min(15.0, (composite - 0.50 * text_sim) * 0.30)
                    final_score = min(100.0, text_sim + max(0.0, context_boost))
                    stage_label = "stage4_context"
                else:
                    final_score = text_sim
            else:
                pop_bonus = min(15.0, (int(sold_qty * 1000) / 10000.0) * 5.0) if apply_context_tiebreak else 0.0
                final_score = min(100.0, text_sim + pop_bonus)

            final_scored.append((final_score, p))

        final_scored.sort(key=lambda x: x[0], reverse=True)
        top_score, top_product = final_scored[0]
        second_final_score = final_scored[1][0] if len(final_scored) > 1 else 0.0
        final_margin = top_score - second_final_score

        # Auto-match threshold: score >= 88 AND margin >= 10
        if top_score >= 88.0 and final_margin >= 10.0:
            return {
                "matched": True,
                "needs_clarification": False,
                "confidence": min(top_score / 100.0, 1.0),
                "product": top_product,
                "candidates": [],
                "stage": stage_label,
            }

        # Ambiguous / Disambiguation band: 65-87 OR (>= 88 with margin < 10)
        if top_score >= 65.0:
            from app.utils.decimal_math import to_money
            candidates = [p for s, p in final_scored[:top_k] if s >= 55.0]
            if not candidates:
                candidates = [top_product]
            return {
                "matched": False,
                "needs_clarification": True,
                "confidence": min(top_score / 100.0, 1.0),
                "product": None,
                "stage": "clarify",
                "clarification_question": f"Multiple items matched '{raw_text}'. Which one do you mean?",
                "candidates": [{
                    "product_id": c.product_id,
                    "name": c.name,
                    "unit": c.unit,
                    "price": to_money(c.price),
                    "brand": c.brand,
                } for c in candidates],
            }

        # Low confidence (< 65) -> not found
        return {
            "matched": False,
            "needs_clarification": False,
            "confidence": min(top_score / 100.0, 1.0),
            "product": None,
            "candidates": [],
            "stage": "unmatched",
        }
