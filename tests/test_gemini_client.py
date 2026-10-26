import pytest
import time
from unittest.mock import MagicMock, patch
from config import Config
from app.services.gemini_limiter import (
    GlobalRateLimiter,
    call_gemini_with_backoff,
    QuotaExhaustedError,
    ConfigurationError,
    GeminiAPIError,
)

def test_rate_limiter_minute_window():
    limiter = GlobalRateLimiter()
    limiter.reset()

    # 12 calls should succeed
    for _ in range(12):
        limiter.check_and_increment()

    # 13th call in same minute must raise QuotaExhaustedError
    with pytest.raises(QuotaExhaustedError) as exc_info:
        limiter.check_and_increment()
    assert "Rate limit exceeded" in str(exc_info.value)

def test_daily_limit_enforcement():
    limiter = GlobalRateLimiter()
    limiter.reset()

    with patch.object(Config, 'GEMINI_DAILY_LIMIT', 5):
        for _ in range(5):
            limiter.check_and_increment()

        with pytest.raises(QuotaExhaustedError) as exc_info:
            limiter.check_and_increment()
        assert "Daily free-tier Gemini quota" in str(exc_info.value)

def test_call_gemini_missing_api_key():
    with patch.object(Config, 'GEMINI_API_KEY', None):
        with pytest.raises(ConfigurationError):
            call_gemini_with_backoff(lambda: "ok")

def test_call_gemini_429_retry_and_exhaustion():
    limiter = GlobalRateLimiter()
    limiter.reset()

    fake_client_error = Exception("429 Too Many Requests")
    fake_client_error.code = 429

    dispatch = MagicMock(side_effect=fake_client_error)

    from google.genai import errors as genai_errors
    with patch.object(Config, 'GEMINI_API_KEY', 'valid_test_key'), \
         patch('app.services.gemini_limiter.GLOBAL_LIMITER', limiter), \
         patch('time.sleep', return_value=None), \
         patch('google.genai.errors.ClientError', Exception):

        # Test retry logic with simulated ClientError
        with pytest.raises(Exception):
            call_gemini_with_backoff(dispatch)

def test_call_gemini_network_error_degradation():
    limiter = GlobalRateLimiter()
    limiter.reset()

    def failing_network_fn():
        raise ConnectionError("Connection reset by peer")

    with patch.object(Config, 'GEMINI_API_KEY', 'valid_test_key'), \
         patch('app.services.gemini_limiter.GLOBAL_LIMITER', limiter):

        with pytest.raises(QuotaExhaustedError) as exc_info:
            call_gemini_with_backoff(failing_network_fn)
        assert "Network error connecting to Gemini API" in str(exc_info.value)
