import os
import json
import logging
import re
from typing import Dict, Any, List, Literal, Optional
import anthropic
from pydantic import BaseModel, Field, ValidationError
from config import Config

logger = logging.getLogger(__name__)


class VoiceIntentItemSchema(BaseModel):
    raw_text: str = Field(min_length=1)
    quantity: float = Field(gt=0)
    unit: Optional[str] = None
    is_reference: bool = False


class VoiceIntentSchema(BaseModel):
    intent: Literal["create_bill", "record_payment", "check_stock", "business_query"]
    items: List[VoiceIntentItemSchema] = Field(default_factory=list)
    customer_name: Optional[str] = None
    payment_status: Optional[Literal["paid", "udhaar"]] = None
    confidence: float = Field(ge=0.0, le=1.0)
    needs_clarification: bool = False

SYSTEM_PROMPT = """You are Vyapar Saarthi AI, a voice-first assistant for Indian kirana stores.
Your task is to parse spoken transcripts (in Marathi, Hindi, Hinglish, or English) into structured JSON.

Rules:
1. Output ONLY valid JSON matching this schema:
{
  "intent": "create_bill" | "record_payment" | "check_stock" | "business_query",
  "items": [
    { "raw_text": "<spoken item name>", "quantity": <number>, "unit": "<unit string or null>", "is_reference": boolean }
  ],
  "customer_name": "<spoken customer name or null>",
  "payment_status": "paid" | "udhaar" | null,
  "confidence": <float between 0.0 and 1.0>,
  "needs_clarification": boolean
}

2. NEVER resolve a database product_id or price. Extract raw item names as spoken (e.g. "aata", "fortune oil", "tur dal").
3. Quantities should be numbers (e.g. "do kilo" -> quantity: 2, unit: "kg"; "aadha kilo" -> quantity: 0.5, unit: "kg"; "ek packet" -> quantity: 1, unit: "packet").
4. Context Awareness:
   - If Context is provided and contains last_referenced_item, and transcript mentions relative modification (e.g. "add two more", "aur do kilo", "change to 3 kg"), use last_referenced_item details and set "is_reference": true.
   - If transcript is a relative modification but NO last_referenced_item exists in Context, extract spoken text as raw_text and set "is_reference": true.
5. If intent is unclear, set confidence low (< 0.6) and needs_clarification: true.
"""

class AIOrchestrationService:
    @staticmethod
    def _preprocess_transcript(transcript: str) -> str:
        """
        Preprocesses transcript: normalizes Devanagari digits, spoken numbers, and unit names ONLY.
        Does NOT extract items or short-circuit AI execution.
        """
        if not transcript:
            return ""
        try:
            from app.services.normalizer import normalize_multilingual
            return normalize_multilingual(transcript)
        except Exception:
            return transcript.strip()

    @staticmethod
    def understand_transcript(transcript: str, context: Dict[str, Any] = None) -> Dict[str, Any]:
        """
        Interprets transcript into structured JSON (AI_SPEC.md §4).
        Respects VOICE_PIPELINE_MODE ('ai_first' vs 'legacy').
        In 'ai_first' mode: Preprocess -> Gemini -> Claude -> Regex Fallback.
        In 'legacy' mode: Regex Fallback -> Gemini -> Claude -> Regex Fallback.
        """
        if not transcript or not transcript.strip():
            return {
                "intent": "create_bill",
                "items": [],
                "customer_name": None,
                "payment_status": "paid",
                "confidence": 0.0,
                "needs_clarification": True
            }

        pipeline_mode = os.environ.get('VOICE_PIPELINE_MODE', getattr(Config, 'VOICE_PIPELINE_MODE', 'ai_first')).lower()

        # ── LEGACY MODE: Pure Local Regex Fallback (Zero Gemini Calls) ──
        if pipeline_mode == 'legacy':
            res = AIOrchestrationService._fallback_parser(transcript)
            res.setdefault('llm_provider_used', 'local_parser')
            res['fallback_triggered'] = True
            return res

        # ── AI FIRST MODE: Preprocess -> Gemini -> Claude -> LocalIntentParser ──
        cleaned_transcript = AIOrchestrationService._preprocess_transcript(transcript)
        from app.services.llm_orchestrator import LLMOrchestrator
        return LLMOrchestrator.understand_utterance(
            transcript=transcript,
            cleaned_transcript=cleaned_transcript,
            system_prompt=SYSTEM_PROMPT,
            schema_cls=VoiceIntentSchema,
            context=context,
            anthropic_mod=anthropic,
        )

    @staticmethod
    def _fallback_parser(transcript: str) -> Dict[str, Any]:
        """
        Tier-3 deterministic fallback parser for multilingual kirana utterances.
        Delegates to LocalIntentParser with Decimal quantities and units.
        """
        from app.services.local_intent_parser import LocalIntentParser
        return LocalIntentParser.parse(transcript)
