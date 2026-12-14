import os
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

def _parse_model_list(raw: str, default: list[str]) -> list[str]:
    if not raw:
        return list(default)
    return [m.strip() for m in raw.split(',') if m.strip()]


class Config:
    FLASK_ENV = os.environ.get('FLASK_ENV', 'development')
    DEBUG = os.environ.get('FLASK_DEBUG', '0') == '1' or FLASK_ENV == 'development'
    SECRET_KEY = os.environ.get('SECRET_KEY', 'dev-secret-key-change-in-production')
    raw_db_url = os.environ.get('DATABASE_URL', 'sqlite:///vyapar_saarthi_dev.db')
    if raw_db_url.startswith("postgres://"):
        raw_db_url = raw_db_url.replace("postgres://", "postgresql://", 1)
    SQLALCHEMY_DATABASE_URI = raw_db_url
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {} if raw_db_url.startswith("sqlite") else {"pool_pre_ping": True}

    # Upload limit (5 MB)
    MAX_CONTENT_LENGTH = int(os.environ.get('MAX_CONTENT_LENGTH', str(5 * 1024 * 1024)))

    # Session Cookie Security
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = 'Lax'
    SESSION_COOKIE_SECURE = os.environ.get('SESSION_COOKIE_SECURE', str(FLASK_ENV == 'production')).lower() == 'true'

    # Feature Flags
    ENABLE_CSRF = os.environ.get('ENABLE_CSRF', 'false').lower() == 'true'
    ENABLE_PG_RLS = os.environ.get('ENABLE_PG_RLS', 'false').lower() == 'true'
    MATCHER_STAGE4_ENABLED = os.environ.get('MATCHER_STAGE4_ENABLED', 'true').lower() == 'true'
    ENABLE_CREDIT_WARNING = os.environ.get('ENABLE_CREDIT_WARNING', 'true').lower() == 'true'
    ENABLE_MARGIN_GUARD = os.environ.get('ENABLE_MARGIN_GUARD', 'true').lower() == 'true'
    ENABLE_BILL_OCR = os.environ.get('ENABLE_BILL_OCR', 'false').lower() == 'true'
    BILL_OCR_PROVIDER = os.environ.get('BILL_OCR_PROVIDER', 'gemini').lower()
    ENABLE_TIER2_FORECAST = os.environ.get('ENABLE_TIER2_FORECAST', 'true').lower() == 'true'
    ENABLE_COPILOT_BRIEFING = os.environ.get('ENABLE_COPILOT_BRIEFING', 'true').lower() == 'true'
    ENABLE_SMART_BUY = os.environ.get('ENABLE_SMART_BUY', 'true').lower() == 'true'
    ENABLE_ONDC_STUB = os.environ.get('ENABLE_ONDC_STUB', 'true').lower() == 'true'
    SMART_BUY_SOLVER = os.environ.get('SMART_BUY_SOLVER', 'greedy').lower()
    ENABLE_OFFLINE_PWA = os.environ.get('ENABLE_OFFLINE_PWA', 'true').lower() == 'true'
    ENABLE_OFFLINE_QUEUE = os.environ.get('ENABLE_OFFLINE_QUEUE', 'true').lower() == 'true'
    
    # Demo Seed Gate (default True for demo mode)
    SEED_DEMO = os.environ.get('SEED_DEMO', 'true').lower() == 'true'

    # AI / STT / Twilio secrets
    ANTHROPIC_API_KEY = os.environ.get('ANTHROPIC_API_KEY')
    ANTHROPIC_FALLBACK_MODEL = os.environ.get('ANTHROPIC_FALLBACK_MODEL', 'claude-haiku-5-5')
    GEMINI_API_KEY = os.environ.get('GEMINI_API_KEY')
    GEMINI_CHAT_MODEL = os.environ.get('GEMINI_CHAT_MODEL', 'gemini-3.8-flash')
    GEMINI_CHAT_FALLBACK_MODELS = _parse_model_list(
        os.environ.get('GEMINI_CHAT_FALLBACK_MODELS'),
        ['gemini-3.8-flash', 'gemini-3.6-flash', 'gemini-3.5-flash-lite', 'gemini-flash-latest'],
    )
    GEMINI_EXTRACTION_MODEL = os.environ.get('GEMINI_EXTRACTION_MODEL', 'gemini-3.5-flash-lite')
    GEMINI_EXTRACTION_FALLBACK_MODELS = _parse_model_list(
        os.environ.get('GEMINI_EXTRACTION_FALLBACK_MODELS'),
        ['gemini-3.5-flash-lite', 'gemini-3.6-flash', 'gemini-flash-latest'],
    )
    GEMINI_STT_MODEL = os.environ.get('GEMINI_STT_MODEL', 'gemini-3.5-flash-lite')
    GEMINI_STT_FALLBACK_MODELS = _parse_model_list(
        os.environ.get('GEMINI_STT_FALLBACK_MODELS'),
        ['gemini-2.5-flash', 'gemini-3.5-flash-lite', 'gemini-flash-latest'],
    )
    GEMINI_DAILY_LIMIT = int(os.environ.get('GEMINI_DAILY_LIMIT', '1400'))
    LLM_TIMEOUT_SECONDS = float(os.environ.get('LLM_TIMEOUT_SECONDS', '4.0'))
    TWILIO_ACCOUNT_SID = os.environ.get('TWILIO_ACCOUNT_SID')
    TWILIO_AUTH_TOKEN = os.environ.get('TWILIO_AUTH_TOKEN')
    TWILIO_WHATSAPP_NUMBER = os.environ.get('TWILIO_WHATSAPP_NUMBER', 'whatsapp:+14155238886')
    TWILIO_PHONE_NUMBER = os.environ.get('TWILIO_PHONE_NUMBER', '')
    # Sarvam AI Text-to-Speech (TTS) & Speech-to-Text (STT) Configuration
    STT_PROVIDER = os.environ.get('STT_PROVIDER', 'sarvam').lower()
    PREFER_SERVER_STT = os.environ.get('PREFER_SERVER_STT', 'true').lower() == 'true'
    STT_TIMEOUT_SECONDS = float(os.environ.get('STT_TIMEOUT_SECONDS', '8.0'))
    SARVAM_API_KEY = os.environ.get('SARVAM_API_KEY')
    SARVAM_STT_MODEL = os.environ.get('SARVAM_STT_MODEL', 'saaras:v4')
    SARVAM_TTS_MODEL = os.environ.get('SARVAM_TTS_MODEL', 'bulbul:v4-flash')
    SARVAM_TTS_SPEAKER = os.environ.get('SARVAM_TTS_SPEAKER', 'aayan')
    SARVAM_TTS_PACE = float(os.environ.get('SARVAM_TTS_PACE', '1.0'))

    # Voice Pipeline Mode ('ai_first' or 'legacy')
    VOICE_PIPELINE_MODE = os.environ.get('VOICE_PIPELINE_MODE', 'ai_first')

    # Observability / Structured Logging
    STRUCTURED_LOGGING = os.environ.get('STRUCTURED_LOGGING', 'true').lower() == 'true'

    # Ask Anything Text-to-SQL (Brain Engine)
    BRAIN_ENABLED = os.environ.get('BRAIN_ENABLED', 'false').lower() == 'true'
    BRAIN_DATABASE_URL = os.environ.get('BRAIN_DATABASE_URL')
    BRAIN_GEMINI_MODEL = os.environ.get('BRAIN_GEMINI_MODEL')
    BRAIN_GEMINI_FALLBACK_MODELS = _parse_model_list(
        os.environ.get('BRAIN_GEMINI_FALLBACK_MODELS'),
        ['gemini-3.8-flash', 'gemini-3.6-flash', 'gemini-3.5-flash-lite', 'gemini-flash-latest'],
    )
    BRAIN_SQL_TIMEOUT_MS = int(os.environ.get('BRAIN_SQL_TIMEOUT_MS', '3000'))
    BRAIN_SQL_MAX_ROWS = int(os.environ.get('BRAIN_SQL_MAX_ROWS', '200'))
    BRAIN_SQL_RATE_PER_MIN = int(os.environ.get('BRAIN_SQL_RATE_PER_MIN', '10'))
    BRAIN_SQL_DAILY_CAP = int(os.environ.get('BRAIN_SQL_DAILY_CAP', '100'))

    @classmethod
    def get_model_chain(cls, primary: str | None, fallbacks: list[str] | None) -> list[str]:
        seen = set()
        chain: list[str] = []
        for m in [primary, *(fallbacks or [])]:
            if m and m not in seen:
                seen.add(m)
                chain.append(m)
        return chain

