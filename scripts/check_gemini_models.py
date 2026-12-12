#!/usr/bin/env python
"""
scripts/check_gemini_models.py
Verifies that configured GA Gemini model IDs are accessible.
Skips cleanly with exit code 0 when GEMINI_API_KEY is unset or a mock placeholder.
Run manually by owner: python scripts/check_gemini_models.py
"""
import os
import sys

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from config import Config


def main() -> int:
    key = getattr(Config, 'GEMINI_API_KEY', None) or ''
    if not key or key.startswith('mock') or key in ('mock_key_for_dev', 'your_gemini_api_key_here'):
        print("NOTICE: GEMINI_API_KEY is not set to a live key. Skipping live model check cleanly.")
        return 0

    try:
        from google import genai
        from google.genai import errors as genai_errors
    except ImportError:
        print("ERROR: google-genai package is not installed.")
        return 1

    client = genai.Client(api_key=key)

    models_to_check = Config.get_model_chain(
        Config.GEMINI_CHAT_MODEL,
        [
            Config.GEMINI_EXTRACTION_MODEL,
            Config.GEMINI_STT_MODEL,
            Config.BRAIN_GEMINI_MODEL,
            *(Config.GEMINI_CHAT_FALLBACK_MODELS or []),
        ],
    )

    print("Checking configured Gemini models for accessibility...")
    failures = 0
    for model_id in models_to_check:
        try:
            client.models.generate_content(
                model=model_id,
                contents="Say: ok",
            )
            print(f"  [OK] {model_id}")
        except genai_errors.ClientError as e:
            failures += 1
            print(f"  [FAIL] ClientError {e.code}: {model_id} — {e.message}")
        except Exception as e:
            failures += 1
            print(f"  [FAIL] Unexpected error: {model_id} — {e}")

    return 1 if failures else 0


if __name__ == '__main__':
    raise SystemExit(main())
