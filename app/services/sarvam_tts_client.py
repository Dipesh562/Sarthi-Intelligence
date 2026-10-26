import os
import re
import logging
from collections import OrderedDict
import threading
from typing import Dict, Any, Optional
import requests
from config import Config

logger = logging.getLogger(__name__)

# Maximum cached synthesized audio clips (e.g., frequent phrases like "Haan sir!")
MAX_CACHE_SIZE = 128

class SarvamTTSClient:
    """
    Client wrapper for Sarvam AI Text-to-Speech (TTS) API.
    Uses the expressive 'aayan' voice persona by default for Chotu AI.
    Falls back gracefully to native client speech synthesis if key is missing or service unavailable.
    """
    SARVAM_ENDPOINT = "https://api.sarvam.ai/text-to-speech"
    DEFAULT_SPEAKER = "aayan"
    DEFAULT_MODEL = "bulbul:v4-flash"
    DEFAULT_PACE = 1.0

    # In-memory LRU cache
    _cache: OrderedDict = OrderedDict()
    _lock = threading.Lock()

    SUPPORTED_LANGUAGES = {
        "hi-IN", "mr-IN", "en-IN", "bn-IN", "gu-IN",
        "ta-IN", "te-IN", "kn-IN", "ml-IN", "pa-IN", "od-IN", "or-IN"
    }

    @classmethod
    def normalize_language_code(cls, lang: Optional[str]) -> str:
        """
        Normalizes short or variant language codes to BCP-47 supported by Sarvam.
        """
        if not lang:
            return "hi-IN"
        l = lang.strip().lower()
        if l in ["hi", "hi-in", "hindi"]:
            return "hi-IN"
        if l in ["mr", "mr-in", "marathi"]:
            return "mr-IN"
        if l in ["en", "en-in", "english"]:
            return "en-IN"
        if l in ["bn", "bn-in", "bengali"]:
            return "bn-IN"
        if l in ["gu", "gu-in", "gujarati"]:
            return "gu-IN"
        if l in ["ta", "ta-in", "tamil"]:
            return "ta-IN"
        if l in ["te", "te-in", "telugu"]:
            return "te-IN"
        if l in ["kn", "kn-in", "kannada"]:
            return "kn-IN"
        if l in ["ml", "ml-in", "malayalam"]:
            return "ml-IN"
        if l in ["pa", "pa-in", "punjabi"]:
            return "pa-IN"
        if l in ["od", "od-in", "or", "or-in", "odia"]:
            return "od-IN"

        # If already formatted like xx-IN
        if lang in cls.SUPPORTED_LANGUAGES:
            return lang
        return "hi-IN"

    @classmethod
    def clean_text_for_speech(cls, text: str) -> str:
        """
        Cleans markdown formatting, emojis, and symbols so Sarvam TTS reads naturally.
        """
        if not text:
            return ""

        t = text
        # Remove markdown bold/italics/backticks/headers/strikethrough
        t = re.sub(r'[*_`#~]', ' ', t)
        # Remove markdown link syntax [text](url) -> text
        t = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', t)
        # Remove bullet markers at line start
        t = re.sub(r'^\s*[-•+]\s*', '', t, flags=re.MULTILINE)
        # Convert currency symbol ₹ to word if isolated
        t = re.sub(r'₹\s*(\d+)', r'\1 rupees', t)
        t = re.sub(r'₹', ' rupees ', t)
        # Remove common chat/status emojis that shouldn't be read out
        t = re.sub(r'[\U00010000-\U0010ffff]', '', t)
        # Collapse repeated whitespace
        t = re.sub(r'\s+', ' ', t).strip()

        # Sarvam Bulbul character limit is 2500
        if len(t) > 2450:
            t = t[:2450].rsplit(' ', 1)[0] + '...'

        return t

    @classmethod
    def get_api_key(cls) -> Optional[str]:
        key = getattr(Config, 'SARVAM_API_KEY', None) or os.environ.get('SARVAM_API_KEY')
        if not key or key.strip().startswith('mock') or key.strip().startswith('your_'):
            return None
        return key.strip()

    @classmethod
    def clear_cache(cls):
        with cls._lock:
            cls._cache.clear()

    @classmethod
    def synthesize_speech(
        cls,
        text: str,
        language_code: Optional[str] = "hi-IN",
        speaker: Optional[str] = None,
        model: Optional[str] = None,
        pace: Optional[float] = None
    ) -> Dict[str, Any]:
        """
        Synthesizes text to speech using Sarvam AI Bulbul TTS API.
        Returns a dictionary with status, audio_base64, mime_type, and speaker.
        """
        cleaned_text = cls.clean_text_for_speech(text)
        if not cleaned_text:
            return {
                "status": "error",
                "message": "Empty text provided for synthesis",
                "audio_base64": None
            }

        target_lang = cls.normalize_language_code(language_code)
        target_speaker = speaker or getattr(Config, 'SARVAM_TTS_SPEAKER', None) or cls.DEFAULT_SPEAKER
        target_model = model or getattr(Config, 'SARVAM_TTS_MODEL', None) or cls.DEFAULT_MODEL
        target_pace = pace if pace is not None else getattr(Config, 'SARVAM_TTS_PACE', cls.DEFAULT_PACE)

        # Check Cache
        cache_key = (cleaned_text, target_lang, target_speaker, target_model, round(float(target_pace), 2))
        with cls._lock:
            if cache_key in cls._cache:
                cls._cache.move_to_end(cache_key)
                cached_data = cls._cache[cache_key]
                return {
                    "status": "success",
                    "audio_base64": cached_data["audio_base64"],
                    "mime_type": cached_data.get("mime_type", "audio/mp3"),
                    "speaker": target_speaker,
                    "model": target_model,
                    "cached": True
                }

        api_key = cls.get_api_key()
        if not api_key:
            return {
                "status": "fallback",
                "message": "SARVAM_API_KEY is not configured",
                "audio_base64": None,
                "fallback": "native_speech_synthesis"
            }

        headers = {
            "api-subscription-key": api_key,
            "Content-Type": "application/json"
        }

        # Bulbul payload structure
        primary_payload = {
            "text": cleaned_text,
            "language_code": target_lang,
            "model": target_model,
            "speaker": target_speaker,
            "pace": float(target_pace),
            "speech_sample_rate": 22050,
            "output_audio_codec": "mp3"
        }

        try:
            resp = requests.post(
                cls.SARVAM_ENDPOINT,
                headers=headers,
                json=primary_payload,
                timeout=6.0
            )

            # If output_audio_codec rejected with 422, retry with audio_format
            if resp.status_code == 422:
                logger.info("[SarvamTTS] Retrying with alternative payload format...")
                fallback_payload = dict(primary_payload)
                del fallback_payload["output_audio_codec"]
                fallback_payload["audio_format"] = "mp3"
                resp = requests.post(
                    cls.SARVAM_ENDPOINT,
                    headers=headers,
                    json=fallback_payload,
                    timeout=6.0
                )

            # If model bulbul:v4-flash rejected or failed with 400/404/422, retry with bulbul:v3
            if resp.status_code in (400, 404, 422) and target_model != "bulbul:v3":
                logger.info("[SarvamTTS] Retrying with bulbul:v3...")
                v3_payload = dict(primary_payload)
                v3_payload["model"] = "bulbul:v3"
                resp = requests.post(
                    cls.SARVAM_ENDPOINT,
                    headers=headers,
                    json=v3_payload,
                    timeout=6.0
                )

            if resp.status_code == 200:
                data = resp.json()
                audios = data.get("audios") or []
                if audios and isinstance(audios, list) and len(audios) > 0:
                    audio_b64 = audios[0]
                    # Cache successful result
                    with cls._lock:
                        if len(cls._cache) >= MAX_CACHE_SIZE:
                            cls._cache.popitem(last=False)
                        cls._cache[cache_key] = {
                            "audio_base64": audio_b64,
                            "mime_type": "audio/mp3"
                        }

                    return {
                        "status": "success",
                        "audio_base64": audio_b64,
                        "mime_type": "audio/mp3",
                        "speaker": target_speaker,
                        "model": target_model,
                        "cached": False
                    }

            logger.warning(
                f"[SarvamTTS] API returned status {resp.status_code}: {resp.text[:200]}"
            )
            return {
                "status": "fallback",
                "message": f"Sarvam API error ({resp.status_code})",
                "audio_base64": None,
                "fallback": "native_speech_synthesis"
            }

        except Exception as e:
            logger.warning(f"[SarvamTTS] Exception during synthesis: {e}")
            return {
                "status": "fallback",
                "message": str(e),
                "audio_base64": None,
                "fallback": "native_speech_synthesis"
            }
