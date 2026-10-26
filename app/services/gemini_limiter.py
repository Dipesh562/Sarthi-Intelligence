import time
import os
from datetime import datetime, timezone, timedelta
from typing import Callable, Any
from config import Config

class QuotaExhaustedError(Exception):
    """Raised when Gemini rate limit or daily quota is exceeded."""
    pass

class ConfigurationError(Exception):
    """Raised when Gemini API key or model configuration is missing or invalid."""
    pass

class GeminiAPIError(Exception):
    """General wrapper for unexpected Gemini API errors."""
    pass

class RoleForbiddenError(PermissionError):
    """Raised when user role does not permit invoking a tool."""
    pass

class GlobalRateLimiter:
    """
    In-memory rate limiter and daily quota tracker for Gemini API free tier.
    - Limits to 12 requests per minute.
    - Tracks daily usage against GEMINI_DAILY_LIMIT (default 1400).
    - Resets daily counter at 00:00 Pacific Time (PT).
    - Manages temporary 60-second cooldown on 429 exhaustion.
    """
    def __init__(self):
        self._minute_calls = []
        self._cooldown_until = 0.0
        self._daily_count = 0
        self._current_pt_date = self._get_pacific_date()

    def _get_pacific_date(self):
        """
        Calculates the current date in US Pacific Time (UTC - 8 or -7 hours).
        Standard US Pacific Time is UTC-8 (PST) and UTC-7 (PDT).
        We use UTC-7 (PDT) during summer/fall and UTC-8 during winter.
        For deterministic daily boundaries, UTC-7 / UTC-8 maps midnight PT to ~12:30 PM IST.
        """
        # Approximating Pacific Time offset as -7 hours during daylight saving / -8 standard
        # Using -7 for PDT (current season):
        pt_tz = timezone(timedelta(hours=-7))
        return datetime.now(pt_tz).date()

    def check_and_increment(self):
        now = time.time()

        # Check cooldown
        if now < self._cooldown_until:
            wait_sec = int(self._cooldown_until - now)
            raise QuotaExhaustedError(f"Gemini API in temporary cooldown. Try again in {wait_sec}s.")

        # Check daily reset
        today_pt = self._get_pacific_date()
        if today_pt != self._current_pt_date:
            self._daily_count = 0
            self._current_pt_date = today_pt

        limit = getattr(Config, 'GEMINI_DAILY_LIMIT', 1400)
        if self._daily_count >= limit:
            raise QuotaExhaustedError(
                f"Daily free-tier Gemini quota ({limit} requests) reached. Resets at midnight Pacific Time."
            )

        # Minute-level sliding window (12 calls / min)
        cutoff = now - 60.0
        self._minute_calls = [t for t in self._minute_calls if t > cutoff]
        if len(self._minute_calls) >= 12:
            earliest = self._minute_calls[0]
            retry_after = max(1, int(60.0 - (now - earliest)))
            raise QuotaExhaustedError(f"Rate limit exceeded (12 calls/min). Retry in {retry_after}s.")

        self._minute_calls.append(now)
        self._daily_count += 1

    def mark_exhausted(self, cooldown_seconds: float = 60.0):
        self._cooldown_until = time.time() + cooldown_seconds

    def reset(self):
        self._minute_calls = []
        self._cooldown_until = 0.0
        self._daily_count = 0
        self._current_pt_date = self._get_pacific_date()

GLOBAL_LIMITER = GlobalRateLimiter()

def call_gemini_with_backoff(dispatch_fn: Callable, *args, **kwargs) -> Any:
    """
    Executes a Gemini API call through the global rate limiter with backoff and error classification.
    """
    key = getattr(Config, 'GEMINI_API_KEY', None)
    if not key or key.startswith('mock') or key == 'mock_key_for_dev':
        raise ConfigurationError("Valid GEMINI_API_KEY is not configured.")

    GLOBAL_LIMITER.check_and_increment()

    try:
        from google.genai import errors as genai_errors
    except ImportError:
        genai_errors = None

    try:
        return dispatch_fn(*args, **kwargs)

    except Exception as err:
        # Check for Google GenAI ClientError / ServerError
        if genai_errors:
            if isinstance(err, genai_errors.ClientError):
                if getattr(err, 'code', None) == 429:
                    # 1 retry after 2s
                    time.sleep(2)
                    try:
                        return dispatch_fn(*args, **kwargs)
                    except Exception as retry_err:
                        GLOBAL_LIMITER.mark_exhausted(cooldown_seconds=60.0)
                        raise QuotaExhaustedError(f"Gemini 429 Rate Limit after retry: {retry_err}")
                elif getattr(err, 'code', None) == 403:
                    raise ConfigurationError(f"Gemini 403 Invalid API key or permission: {err}")
                else:
                    raise GeminiAPIError(f"Gemini ClientError {getattr(err, 'code', '')}: {err}")

            elif isinstance(err, genai_errors.ServerError):
                if getattr(err, 'code', None) in (500, 503):
                    GLOBAL_LIMITER.mark_exhausted(cooldown_seconds=30.0)
                    raise QuotaExhaustedError(f"Gemini ServerError {err.code} temporary degradation.")
                raise GeminiAPIError(f"Gemini ServerError: {err}")

        # Check for standard network / socket errors
        if isinstance(err, (ConnectionError, TimeoutError, OSError)):
            GLOBAL_LIMITER.mark_exhausted(cooldown_seconds=30.0)
            raise QuotaExhaustedError(f"Network error connecting to Gemini API: {err}")

        # Re-raise custom quota errors
        if isinstance(err, (QuotaExhaustedError, ConfigurationError, RoleForbiddenError)):
            raise

        raise GeminiAPIError(f"Unexpected Gemini error: {err}")
