#!/usr/bin/env python
"""
scripts/check_gemini_models.py
Verifies that configured Gemini model IDs are accessible on the free tier.
Run before deployment: python scripts/check_gemini_models.py
"""
import os
import sys
from dotenv import load_dotenv

load_dotenv()

KEY = os.environ.get('GEMINI_API_KEY', '')
if not KEY or KEY.startswith('mock') or KEY == 'mock_key_for_dev':
    print("NOTICE: GEMINI_API_KEY is not set to a live key. Mock/dev mode active.")
    sys.exit(0)

try:
    from google import genai
    from google.genai import errors as genai_errors
except ImportError:
    print("ERROR: google-genai package is not installed.")
    sys.exit(1)

client = genai.Client(api_key=KEY)

MODELS_TO_CHECK = [
    os.environ.get('GEMINI_CHAT_MODEL', 'gemini-2.5-flash'),
    os.environ.get('GEMINI_STT_MODEL', 'gemini-2.5-flash'),
    'gemini-2.5-flash',
    'gemini-flash-latest',
]

print("Checking configured Gemini models for free tier accessibility...")
for model_id in set(MODELS_TO_CHECK):
    try:
        response = client.models.generate_content(
            model=model_id,
            contents="Say: ok",
        )
        print(f"  [OK] {model_id}")
    except genai_errors.ClientError as e:
        print(f"  [FAIL] ClientError {e.code}: {model_id} — {e.message}")
    except Exception as e:
        print(f"  [FAIL] Unexpected error: {model_id} — {e}")
