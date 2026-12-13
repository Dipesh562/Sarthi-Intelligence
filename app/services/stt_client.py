from __future__ import annotations

import json
import logging
from abc import ABC, abstractmethod
from decimal import Decimal
from typing import Any, Dict, List, Optional

import requests
from pydantic import BaseModel, Field, ValidationError

from config import Config
from app.services.llm_orchestrator import run_with_timeout

logger = logging.getLogger(__name__)


class STTResponseSchema(BaseModel):
    transcript: str
    confidence: float = Field(ge=0.0, le=1.0)
    language_detected: str


def _infer_mime_type(filename: Optional[str]) -> str:
    mime_type = "audio/wav"
    if filename:
        fn_lower = filename.lower()
        if fn_lower.endswith(".webm"):
            mime_type = "audio/webm"
        elif fn_lower.endswith(".mp3"):
            mime_type = "audio/mp3"
        elif fn_lower.endswith(".ogg"):
            mime_type = "audio/ogg"
        elif fn_lower.endswith(".m4a"):
            mime_type = "audio/m4a"
    return mime_type


def get_store_stt_vocabulary(
    store_id: Optional[int],
    limit: int = 50,
    max_chars: int = 64,
) -> List[str]:
    """
    Returns up to `limit` (default 50) store-specific vocabulary keyterms
    (top SKUs by sales velocity + confirmed/curated synonyms), each <= `max_chars` (64).
    Passed symmetrically to BOTH Sarvam Saaras v4 keyterms and Gemini STT prompt (X1 fair A/B).
    """
    if not store_id:
        return []
    try:
        from flask import has_app_context
        if not has_app_context():
            return []

        from sqlalchemy import func
        from app.extensions import db
        from app.models import Product, ProductSynonym, Transaction, TransactionItem

        vel_rows = (
            db.session.query(
                TransactionItem.product_id,
                func.sum(TransactionItem.quantity).label("qty_sum"),
            )
            .join(Transaction, Transaction.txn_id == TransactionItem.txn_id)
            .filter(Transaction.store_id == store_id)
            .group_by(TransactionItem.product_id)
            .all()
        )
        vel_map = {pid: Decimal(str(qty or 0)) for pid, qty in vel_rows}

        products = Product.query.filter_by(store_id=store_id, is_active=True).all()
        products.sort(key=lambda p: (vel_map.get(p.product_id, Decimal("0")), -p.product_id), reverse=True)

        terms: List[str] = []
        seen = set()

        def _add_term(raw: Optional[str]) -> None:
            t = (raw or "").strip()
            if not t:
                return
            t_cut = t[:max_chars].strip()
            key = t_cut.lower()
            if key and key not in seen and len(terms) < limit:
                seen.add(key)
                terms.append(t_cut)

        for p in products:
            _add_term(p.name)
            if len(terms) >= limit:
                break

        if len(terms) < limit:
            syns = ProductSynonym.query.filter(
                (ProductSynonym.store_id == store_id) | (ProductSynonym.store_id.is_(None)),
                ProductSynonym.maps_to_product_id.isnot(None),
            ).order_by(ProductSynonym.evidence_count.desc()).all()
            for s in syns:
                if (not s.is_auto_learned) or (s.evidence_count or 1) >= 2:
                    _add_term(s.term)
                    if len(terms) >= limit:
                        break

        return terms[:limit]
    except Exception as err:
        logger.warning("STT vocabulary lookup notice: %s", err)
        return []


class STTProvider(ABC):
    name: str = "base"

    @abstractmethod
    def transcribe(
        self,
        audio_bytes: bytes,
        *,
        filename: Optional[str] = None,
        language_hint: Optional[str] = None,
        vocabulary: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        raise NotImplementedError


class GeminiSTTProvider(STTProvider):
    name = "gemini"

    def transcribe(
        self,
        audio_bytes: bytes,
        *,
        filename: Optional[str] = None,
        language_hint: Optional[str] = None,
        vocabulary: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        gemini_key = getattr(Config, "GEMINI_API_KEY", None)
        if not gemini_key or gemini_key.startswith("mock") or gemini_key == "mock_key_for_dev":
            return {
                "transcript": "",
                "confidence": 0.0,
                "language_detected": language_hint or "unknown",
                "provider": self.name,
                "error": "STT_UNAVAILABLE",
                "fallback_to_web_speech": True,
            }

        mime_type = _infer_mime_type(filename)
        vocab = [v[:64].strip() for v in (vocabulary or []) if v and v.strip()][:50]
        vocab_clause = f" Store vocabulary keyterms: {', '.join(vocab)}." if vocab else ""

        try:
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=gemini_key)
            audio_part = types.Part.from_bytes(data=audio_bytes, mime_type=mime_type)

            prompt = (
                f"Listen to this Indian store merchant's spoken voice command. "
                f"Preferred language hint: {language_hint or 'hi-IN'}.{vocab_clause} "
                f"Transcribe the audio accurately in its spoken language (Hindi/Marathi/Hinglish/English). "
                f"Return ONLY valid JSON matching this schema: "
                f"{{\"transcript\": \"<exact spoken text>\", \"confidence\": <float 0.0 to 1.0>, \"language_detected\": \"hi-IN\"|\"mr-IN\"|\"en-IN\"}}"
            )

            configured_stt_model = getattr(Config, "GEMINI_STT_MODEL", None)
            models_to_try = Config.get_model_chain(
                configured_stt_model,
                getattr(Config, "GEMINI_STT_FALLBACK_MODELS", None),
            )
            timeout_sec = float(getattr(Config, "STT_TIMEOUT_SECONDS", 8.0))

            for model_name in models_to_try:
                try:
                    response = run_with_timeout(
                        lambda m=model_name: client.models.generate_content(
                            model=m,
                            contents=[audio_part, prompt],
                            config=types.GenerateContentConfig(
                                response_mime_type="application/json",
                                response_schema=STTResponseSchema,
                            ),
                        ),
                        timeout_seconds=timeout_sec,
                    )
                    if getattr(response, "text", None):
                        parsed = json.loads(response.text.strip())
                        validated = STTResponseSchema.model_validate(parsed)
                        return {
                            "transcript": validated.transcript.strip(),
                            "confidence": float(validated.confidence),
                            "language_detected": validated.language_detected or (language_hint or "hi-IN"),
                            "provider": self.name,
                            "model": model_name,
                            "keyterms_used": vocab,
                        }
                except (json.JSONDecodeError, ValidationError, Exception) as sub_err:
                    logger.warning("STTClient Gemini audio model (%s) notice: %s", model_name, sub_err)
        except Exception as err:
            logger.warning("STTClient Gemini audio transcription error: %s", err)

        return {
            "transcript": "",
            "confidence": 0.0,
            "language_detected": language_hint or "unknown",
            "provider": self.name,
            "error": "STT_UNAVAILABLE",
            "fallback_to_web_speech": True,
        }


class SarvamSaarasProvider(STTProvider):
    name = "sarvam"
    API_URL = "https://api.sarvam.ai/speech-to-text"

    def transcribe(
        self,
        audio_bytes: bytes,
        *,
        filename: Optional[str] = None,
        language_hint: Optional[str] = None,
        vocabulary: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        sarvam_key = getattr(Config, "SARVAM_API_KEY", None)
        if not sarvam_key or sarvam_key.startswith("mock"):
            return {
                "transcript": "",
                "confidence": 0.0,
                "language_detected": language_hint or "unknown",
                "provider": self.name,
                "error": "STT_UNAVAILABLE",
                "fallback_to_web_speech": True,
            }

        mime_type = _infer_mime_type(filename)
        keyterms = [v[:64].strip() for v in (vocabulary or []) if v and v.strip()][:50]
        timeout_sec = float(getattr(Config, "STT_TIMEOUT_SECONDS", 8.0))
        model_id = getattr(Config, "SARVAM_STT_MODEL", "saaras:v4")

        payload: Dict[str, Any] = {
            "model": model_id,
            "language_code": language_hint or "unknown",
        }
        if keyterms:
            payload["keyterms"] = json.dumps(keyterms, ensure_ascii=False)

        try:
            resp = requests.post(
                self.API_URL,
                headers={"api-subscription-key": sarvam_key},
                files={"file": (filename or "audio.wav", audio_bytes, mime_type)},
                data=payload,
                timeout=timeout_sec,
            )
            if resp.status_code == 200:
                body = resp.json() or {}
                transcript = (body.get("transcript") or "").strip()
                if transcript:
                    return {
                        "transcript": transcript,
                        "confidence": float(body.get("confidence", 0.90)),
                        "language_detected": body.get("language_code") or (language_hint or "hi-IN"),
                        "provider": self.name,
                        "model": model_id,
                        "keyterms_used": keyterms,
                    }
            logger.warning("Sarvam STT non-200 or empty response: status=%s", getattr(resp, "status_code", None))
        except Exception as err:
            logger.warning("Sarvam STT request failed/timed out: %s", err)

        return {
            "transcript": "",
            "confidence": 0.0,
            "language_detected": language_hint or "unknown",
            "provider": self.name,
            "error": "STT_UNAVAILABLE",
            "fallback_to_web_speech": True,
        }


class STTClient:
    """
    Facade over STTProvider adapters (GeminiSTTProvider, SarvamSaarasProvider).
    Routes to configured Config.STT_PROVIDER and gracefully falls back across providers
    or instructs frontend Web Speech fallback (`fallback_to_web_speech=True`).
    """

    @staticmethod
    def get_provider(provider_name: Optional[str] = None) -> STTProvider:
        name = (provider_name or getattr(Config, "STT_PROVIDER", "gemini") or "gemini").strip().lower()
        if name == "sarvam":
            return SarvamSaarasProvider()
        return GeminiSTTProvider()

    @staticmethod
    def transcribe_audio(
        audio_bytes: bytes,
        filename: Optional[str] = None,
        language_hint: Optional[str] = None,
        store_id: Optional[int] = None,
        provider: Optional[str] = None,
        vocabulary: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        if not audio_bytes or len(audio_bytes) < 10:
            return {
                "transcript": "",
                "confidence": 0.0,
                "language_detected": language_hint or "unknown",
                "error": "STT_UNAVAILABLE",
                "fallback_to_web_speech": True,
            }

        vocab = vocabulary if vocabulary is not None else get_store_stt_vocabulary(store_id)
        primary = STTClient.get_provider(provider)
        res = primary.transcribe(
            audio_bytes,
            filename=filename,
            language_hint=language_hint,
            vocabulary=vocab,
        )
        if not res.get("error"):
            return res

        # Cross-provider fallback when primary was sarvam -> try Gemini before giving up to Web Speech
        if primary.name == "sarvam":
            sec = GeminiSTTProvider().transcribe(
                audio_bytes,
                filename=filename,
                language_hint=language_hint,
                vocabulary=vocab,
            )
            if not sec.get("error"):
                return sec

        return res
