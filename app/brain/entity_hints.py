import re
from typing import Dict, Any, List, Optional
from rapidfuzz import fuzz
from app.models import Product, Customer
from app.services.product_matching import ProductMatchingEngine, _normalize_multilingual

# Words commonly used in retail analytics queries that should not be mistaken for product names
QUERY_STOPWORDS = {
    # Commerce concepts
    'sale', 'sales', 'vikri', 'bika', 'biki', 'bike', 'bikri', 'vikle', 'khaple', 'total', 'profit', 'nafa', 'fayda', 'nuksan', 'loss',
    'margin', 'udhaar', 'khata', 'baki', 'balance', 'due', 'bill', 'bills', 'bille', 'cash', 'jama', 'naame', 'credit',
    'stock', 'mal', 'maal', 'saman', 'vastu', 'inventory', 'bhav', 'rate', 'kimmat', 'price',
    # Quantifiers & Superlatives
    'sabse', 'zyada', 'jyada', 'jast', 'sarvaat', 'sarvadhik', 'adhik', 'kam', 'kami', 'top', 'bottom', 'highest', 'lowest',
    'average', 'avg', 'sari', 'sarv', 'all', 'ekun', 'kul',
    # Question & Interrogative words
    'kiti', 'kitna', 'kitne', 'kitni', 'konte', 'kaun', 'kaunsa', 'kaunse', 'kaunsi', 'konta', 'konti', 'kontehi',
    'kis', 'kiska', 'kiski', 'kiske', 'konacha', 'konache', 'konachi', 'kasa', 'kashi', 'kashe', 'kaise', 'kaisa', 'kyon',
    # Temporal
    'aaj', 'kal', 'parso', 'today', 'yesterday', 'this', 'month', 'week', 'year', 'last', 'gelya', 'pichle', 'halichya',
    'mahina', 'mahine', 'mahinyat', 'athavada', 'divas', 'divsat', 'days', 'hour', 'taas', 'time', 'tarikh', 'date',
    # Particles & Prepositions
    'madhe', 'me', 'mein', 'hai', 'aahe', 'aahet', 'hain', 'hota', 'hoti', 'hote', 'zali', 'jhali', 'hua', 'hui',
    'batao', 'sang', 'show', 'list', 'dakhva', 'bol', 'dekh', 'dekho', 'customer', 'customers', 'grahak', 'product',
    'products', 'item', 'items', 'dukan', 'store', 'shop', 'par', 'pe', 'se', 'ne', 'ko', 'ka', 'ki', 'ke', 'cha', 'chi', 'che'
}

class EntityHintsEngine:
    """
    Pre-LLM Entity Hint Extractor for shop owner queries.
    Identifies specific products and customers before calling LLM, saving tokens
    and preventing entity hallucinations.
    """

    @classmethod
    def resolve_hints(cls, store_id: int, question: str) -> Dict[str, Any]:
        """
        Analyzes the user's question against the active store's products and customers.
        Returns:
            {
                "product_hint": Optional[Dict[str, Any]],  # {"id": int, "name": str}
                "customer_hint": Optional[Dict[str, Any]], # {"id": int, "name": str}
                "disambiguation_needed": bool,
                "disambiguation_type": Optional[str],      # "product" or "customer"
                "candidates": List[Dict[str, Any]]
            }
        """
        if not question or not question.strip():
            return {
                "product_hint": None,
                "customer_hint": None,
                "disambiguation_needed": False,
                "disambiguation_type": None,
                "candidates": []
            }

        q_clean = question.strip()

        # 1. Check Customer Hints First
        cust_result = cls._match_customer(store_id, q_clean)
        if cust_result.get("disambiguation_needed"):
            return {
                "product_hint": None,
                "customer_hint": None,
                "disambiguation_needed": True,
                "disambiguation_type": "customer",
                "candidates": cust_result["candidates"]
            }

        customer_hint = cust_result.get("hint")

        # 2. Check Product Hints
        prod_result = cls._match_product(store_id, q_clean)
        if prod_result.get("disambiguation_needed"):
            return {
                "product_hint": None,
                "customer_hint": customer_hint,
                "disambiguation_needed": True,
                "disambiguation_type": "product",
                "candidates": prod_result["candidates"]
            }

        product_hint = prod_result.get("hint")

        return {
            "product_hint": product_hint,
            "customer_hint": customer_hint,
            "disambiguation_needed": False,
            "disambiguation_type": None,
            "candidates": []
        }

    @classmethod
    def _match_customer(cls, store_id: int, question: str) -> Dict[str, Any]:
        """
        Fuzzy matches question against customer names in the store.
        """
        words = re.findall(r'\b[a-zA-Z0-9_\u0900-\u097F]+\b', question.lower())
        clean_words = [w for w in words if w not in QUERY_STOPWORDS and len(w) >= 3]
        if not clean_words:
            return {"hint": None, "disambiguation_needed": False, "candidates": []}

        customers = Customer.query.filter_by(store_id=store_id).all()
        if not customers:
            return {"hint": None, "disambiguation_needed": False, "candidates": []}

        # Normalize question
        q_norm = question.lower()

        # Score customers
        scored = []
        for c in customers:
            c_name_norm = c.name.lower().strip()
            if not c_name_norm or len(c_name_norm) < 2:
                continue

            # Check full name exact match
            if re.search(r'\b' + re.escape(c_name_norm) + r'\b', q_norm):
                score = 100
            else:
                # Check individual name components (e.g. "Suresh" for "Suresh Patil")
                name_parts = [p for p in c_name_norm.split() if len(p) >= 3 and p not in QUERY_STOPWORDS]
                part_matches = [p for p in name_parts if re.search(r'\b' + re.escape(p) + r'\b', q_norm)]
                if part_matches:
                    score = 90
                else:
                    score = max(
                        fuzz.partial_ratio(c_name_norm, q_norm),
                        max([fuzz.partial_ratio(p, q_norm) for p in name_parts], default=0)
                    )

            if score >= 80:
                scored.append((score, c))

        if not scored:
            return {"hint": None, "disambiguation_needed": False, "candidates": []}

        scored.sort(key=lambda x: x[0], reverse=True)
        top_score, top_c = scored[0]

        # Check if multiple customers have very close scores (within 5 points)
        close_matches = [c for s, c in scored if s >= 80 and abs(s - top_score) <= 5]
        if len(close_matches) > 1 and top_score < 95:
            return {
                "hint": None,
                "disambiguation_needed": True,
                "candidates": [{"id": c.customer_id, "name": c.name} for c in close_matches[:5]]
            }

        return {
            "hint": {"id": top_c.customer_id, "name": top_c.name},
            "disambiguation_needed": False,
            "candidates": []
        }

    @classmethod
    def _match_product(cls, store_id: int, question: str) -> Dict[str, Any]:
        """
        Fuzzy matches question against products in the store, removing common query stop words.
        """
        words = re.findall(r'\b[a-zA-Z0-9_\u0900-\u097F]+\b', question.lower())
        clean_words = [w for w in words if w not in QUERY_STOPWORDS and len(w) >= 3]
        if not clean_words:
            return {"hint": None, "disambiguation_needed": False, "candidates": []}

        candidate_phrase = " ".join(clean_words)
        if len(candidate_phrase.strip()) < 3:
            return {"hint": None, "disambiguation_needed": False, "candidates": []}

        # Try ProductMatchingEngine
        match_res = ProductMatchingEngine.match_product(store_id, candidate_phrase, top_k=3)
        confidence = match_res.get("confidence", 0.0)

        # Only accept when confidence is high enough to be an intentional product query
        if confidence >= 0.70:
            if match_res.get("needs_clarification") and match_res.get("candidates"):
                return {
                    "hint": None,
                    "disambiguation_needed": True,
                    "candidates": [{
                        "id": c["product_id"],
                        "name": c["name"]
                    } for c in match_res["candidates"]]
                }

            if match_res.get("matched") and match_res.get("product"):
                prod = match_res["product"]
                return {
                    "hint": {"id": prod.product_id, "name": prod.name},
                    "disambiguation_needed": False,
                    "candidates": []
                }

        # Direct token-set fallback across store catalog
        products = Product.query.filter_by(store_id=store_id, is_active=True).all()
        if not products:
            return {"hint": None, "disambiguation_needed": False, "candidates": []}

        scored = []
        for p in products:
            p_name = p.name.lower()
            ratio = fuzz.token_set_ratio(p_name, candidate_phrase)
            if ratio >= 85:
                scored.append((ratio, p))

        if not scored:
            return {"hint": None, "disambiguation_needed": False, "candidates": []}

        scored.sort(key=lambda x: x[0], reverse=True)
        top_score, top_p = scored[0]

        if top_score < 85:
            return {"hint": None, "disambiguation_needed": False, "candidates": []}

        close = [p for s, p in scored if s >= 80 and abs(s - top_score) <= 5]
        if len(close) > 1 and top_score < 95:
            return {
                "hint": None,
                "disambiguation_needed": True,
                "candidates": [{"id": p.product_id, "name": p.name} for p in close[:5]]
            }

        return {
            "hint": {"id": top_p.product_id, "name": top_p.name},
            "disambiguation_needed": False,
            "candidates": []
        }
