import os
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

class Config:
    DEBUG = os.environ.get('FLASK_DEBUG', '0') == '1' or os.environ.get('FLASK_ENV') == 'development'
    SECRET_KEY = os.environ.get('SECRET_KEY', 'dev-secret-key-change-in-production')
    raw_db_url = os.environ.get('DATABASE_URL', 'sqlite:///vyapar_saarthi_dev.db')
    if raw_db_url.startswith("postgres://"):
        raw_db_url = raw_db_url.replace("postgres://", "postgresql://", 1)
    SQLALCHEMY_DATABASE_URI = raw_db_url
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    
    # Session Cookie Security
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = 'Lax'
    
    # Demo Seed Gate (default True for demo mode)
    SEED_DEMO = os.environ.get('SEED_DEMO', 'true').lower() == 'true'

    # AI / STT / Twilio secrets
    ANTHROPIC_API_KEY = os.environ.get('ANTHROPIC_API_KEY')
    GEMINI_API_KEY = os.environ.get('GEMINI_API_KEY')
    GEMINI_CHAT_MODEL = os.environ.get('GEMINI_CHAT_MODEL', 'gemini-3-flash-preview')
    GEMINI_STT_MODEL = os.environ.get('GEMINI_STT_MODEL', 'gemini-flash-latest')
    GEMINI_DAILY_LIMIT = int(os.environ.get('GEMINI_DAILY_LIMIT', '1400'))
    TWILIO_ACCOUNT_SID = os.environ.get('TWILIO_ACCOUNT_SID')
    # Sarvam AI Text-to-Speech (TTS) Configuration
    SARVAM_API_KEY = os.environ.get('SARVAM_API_KEY')
    SARVAM_TTS_MODEL = os.environ.get('SARVAM_TTS_MODEL', 'bulbul:v4-flash')
    SARVAM_TTS_SPEAKER = os.environ.get('SARVAM_TTS_SPEAKER', 'aayan')
    SARVAM_TTS_PACE = float(os.environ.get('SARVAM_TTS_PACE', '1.0'))

    # Voice Pipeline Mode ('ai_first' or 'legacy')
    VOICE_PIPELINE_MODE = os.environ.get('VOICE_PIPELINE_MODE', 'legacy')

    # Ask Anything Text-to-SQL (Brain Engine)
    BRAIN_ENABLED = os.environ.get('BRAIN_ENABLED', 'false').lower() == 'true'
    BRAIN_GEMINI_MODEL = os.environ.get('BRAIN_GEMINI_MODEL')
    BRAIN_SQL_TIMEOUT_MS = int(os.environ.get('BRAIN_SQL_TIMEOUT_MS', '3000'))
    BRAIN_SQL_MAX_ROWS = int(os.environ.get('BRAIN_SQL_MAX_ROWS', '200'))
    BRAIN_SQL_RATE_PER_MIN = int(os.environ.get('BRAIN_SQL_RATE_PER_MIN', '10'))
    BRAIN_SQL_DAILY_CAP = int(os.environ.get('BRAIN_SQL_DAILY_CAP', '100'))

