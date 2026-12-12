import os
import json
import logging
from typing import Dict, Any
from pydantic import BaseModel, Field, ValidationError
from config import Config

logger = logging.getLogger(__name__)


class STTResponseSchema(BaseModel):
    transcript: str
    confidence: float = Field(ge=0.0, le=1.0)
    language_detected: str

class STTClient:
    @staticmethod
    def transcribe_audio(audio_bytes: bytes, filename: str = None, language_hint: str = None) -> Dict[str, Any]:
        """
        Speech-to-Text client wrapper using Gemini Multimodal Audio API (VOICE_SPEC.md §7).
        Transcribes Marathi, Hindi, Hinglish, or English audio streams.
        Returns STT_UNAVAILABLE error if service is unconfigured or fails.
        """
        if not audio_bytes or len(audio_bytes) < 10:
            return {
                "transcript": "",
                "confidence": 0.0,
                "language_detected": language_hint or "unknown",
                "error": "STT_UNAVAILABLE"
            }

        gemini_key = Config.GEMINI_API_KEY
        if not gemini_key or gemini_key.startswith('mock') or gemini_key == 'mock_key_for_dev':
            return {
                "transcript": "",
                "confidence": 0.0,
                "language_detected": language_hint or "unknown",
                "error": "STT_UNAVAILABLE"
            }

        # Determine MIME type from filename extension
        mime_type = "audio/wav"
        if filename:
            fn_lower = filename.lower()
            if fn_lower.endswith('.webm'):
                mime_type = "audio/webm"
            elif fn_lower.endswith('.mp3'):
                mime_type = "audio/mp3"
            elif fn_lower.endswith('.ogg'):
                mime_type = "audio/ogg"
            elif fn_lower.endswith('.m4a'):
                mime_type = "audio/m4a"

        try:
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=gemini_key)
            audio_part = types.Part.from_bytes(data=audio_bytes, mime_type=mime_type)

            prompt = (
                f"Listen to this Indian store merchant's spoken voice command. "
                f"Preferred language hint: {language_hint or 'hi-IN'}. "
                f"Transcribe the audio accurately in its spoken language (Hindi/Marathi/Hinglish/English). "
                f"Return ONLY valid JSON matching this schema: "
                f"{{\"transcript\": \"<exact spoken text>\", \"confidence\": <float 0.0 to 1.0>, \"language_detected\": \"hi-IN\"|\"mr-IN\"|\"en-IN\"}}"
            )

            configured_stt_model = getattr(Config, 'GEMINI_STT_MODEL', None)
            models_to_try = Config.get_model_chain(
                configured_stt_model,
                getattr(Config, 'GEMINI_STT_FALLBACK_MODELS', None),
            )

            for model_name in models_to_try:
                try:
                    response = client.models.generate_content(
                        model=model_name,
                        contents=[audio_part, prompt],
                        config=types.GenerateContentConfig(
                            response_mime_type="application/json",
                            response_schema=STTResponseSchema,
                        )
                    )

                    if response.text:
                        parsed = json.loads(response.text.strip())
                        validated = STTResponseSchema.model_validate(parsed)
                        return {
                            "transcript": validated.transcript.strip(),
                            "confidence": float(validated.confidence),
                            "language_detected": validated.language_detected or (language_hint or "hi-IN")
                        }
                except (json.JSONDecodeError, ValidationError, Exception) as sub_err:
                    logger.warning("STTClient Gemini audio model (%s) notice: %s", model_name, sub_err)

        except Exception as err:
            logger.warning("STTClient audio transcription error: %s", err)

        return {
            "transcript": "",
            "confidence": 0.0,
            "language_detected": language_hint or "unknown",
            "error": "STT_UNAVAILABLE"
        }
