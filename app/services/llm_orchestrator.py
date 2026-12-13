from __future__ import annotations

import json
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from typing import Any, Callable, Dict, Optional

from pydantic import ValidationError

from config import Config
from app.services.gemini_limiter import CircuitBreaker, GLOBAL_LIMITER, QuotaExhaustedError
from app.services.local_intent_parser import LocalIntentParser

logger = logging.getLogger(__name__)

# Dedicated circuit breaker for Anthropic fallback (Gemini circuit lives on GLOBAL_LIMITER)
ANTHROPIC_CIRCUIT = CircuitBreaker(failure_threshold=3, cooldown_seconds=30.0)


def run_with_timeout(fn: Callable[[], Any], timeout_seconds: Optional[float] = None) -> Any:
    """Runs an external LLM call in a bounded worker thread with a hard timeout."""
    timeout = timeout_seconds if timeout_seconds is not None else float(getattr(Config, "LLM_TIMEOUT_SECONDS", 4.0))
    executor = ThreadPoolExecutor(max_workers=1)
    future = executor.submit(fn)
    try:
        return future.result(timeout=timeout)
    except FuturesTimeoutError as err:
        future.cancel()
        raise TimeoutError(f"LLM call exceeded timeout of {timeout:.1f}s") from err
    finally:
        executor.shutdown(wait=False, cancel_futures=True)


def _is_configured_key(key: Optional[str]) -> bool:
    return bool(key and not key.startswith("mock") and key != "mock_key_for_dev")


def _extract_json_object(raw_text: str) -> Optional[Dict[str, Any]]:
    raw = (raw_text or "").strip()
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", raw, re.DOTALL)
        if match:
            return json.loads(match.group(0))
        raise


def _classify_provider_transient_error(err: Exception) -> bool:
    """Returns True for rate-limit (429), 5xx outages, and network/timeout failures."""
    if isinstance(err, (TimeoutError, ConnectionError, OSError, QuotaExhaustedError)):
        return True
    code = getattr(err, "code", None) or getattr(err, "status_code", None)
    if code in (429, 500, 502, 503, 504):
        return True
    msg = str(err).lower()
    return any(tok in msg for tok in ("429", "503", "500", "timeout", "timed out", "temporarily unavailable", "quota"))


class LLMOrchestrator:
    """
    Bounded-latency, circuit-broken LLM orchestration layer:
      Tier 1: Gemini (Config-driven model chain, hard timeout, Pydantic response_schema)
      Tier 2: Anthropic Claude fallback (Config-driven model, hard timeout, schema validation)
      Tier 3: LocalIntentParser (<100ms deterministic offline parser)
    """

    @staticmethod
    def understand_utterance(
        transcript: str,
        cleaned_transcript: str,
        system_prompt: str,
        schema_cls: Any,
        context: Optional[Dict[str, Any]] = None,
        anthropic_mod: Any = None,
    ) -> Dict[str, Any]:
        gemini_key = getattr(Config, "GEMINI_API_KEY", None)
        anthropic_key = getattr(Config, "ANTHROPIC_API_KEY", None)
        timeout_sec = float(getattr(Config, "LLM_TIMEOUT_SECONDS", 4.0))
        ctx_json = json.dumps(context or {})
        prompt_content = (
            f'Spoken Transcript: "{transcript}"\n'
            f'Cleaned Transcript: "{cleaned_transcript}"\n'
            f"Context: {ctx_json}"
        )

        # ── Tier 1: Gemini (only if configured and circuit is closed) ──
        if _is_configured_key(gemini_key) and not GLOBAL_LIMITER.is_circuit_open():
            ext_primary = getattr(Config, "GEMINI_EXTRACTION_MODEL", None)
            ext_fallbacks = getattr(Config, "GEMINI_EXTRACTION_FALLBACK_MODELS", None)
            gemini_chain = Config.get_model_chain(
                ext_primary if ext_primary is not None else getattr(Config, "GEMINI_CHAT_MODEL", None),
                ext_fallbacks if ext_fallbacks is not None else getattr(Config, "GEMINI_CHAT_FALLBACK_MODELS", None),
            )
            for model_name in gemini_chain:
                try:
                    from google import genai
                    from google.genai import types

                    def _call_gemini(m=model_name):
                        client = genai.Client(api_key=gemini_key)
                        return client.models.generate_content(
                            model=m,
                            contents=prompt_content,
                            config=types.GenerateContentConfig(
                                system_instruction=system_prompt,
                                response_mime_type="application/json",
                                response_schema=schema_cls,
                            ),
                        )

                    GLOBAL_LIMITER.check_and_increment()
                    response = run_with_timeout(_call_gemini, timeout_seconds=timeout_sec)
                    if getattr(response, "text", None):
                        parsed = json.loads(response.text.strip())
                        validated = schema_cls.model_validate(parsed)
                        GLOBAL_LIMITER.record_success()
                        out = validated.model_dump()
                        out["llm_provider_used"] = f"gemini:{model_name}"
                        out["fallback_triggered"] = False
                        out["match_tier"] = "tier1_gemini"
                        return out
                    raise ValueError("Empty Gemini response text")
                except (json.JSONDecodeError, ValidationError, Exception) as gemini_err:
                    if _classify_provider_transient_error(gemini_err):
                        GLOBAL_LIMITER.record_failure(cooldown_seconds=30.0)
                    logger.warning("LLMOrchestrator Gemini (%s) fallback notice: %s", model_name, gemini_err)

        # ── Tier 2: Anthropic Claude fallback (circuit-broken + 4s timeout) ──
        if _is_configured_key(anthropic_key) and not ANTHROPIC_CIRCUIT.is_open():
            try:
                anth_pkg = anthropic_mod
                if anth_pkg is None:
                    import anthropic as anth_pkg

                anthropic_model = getattr(Config, "ANTHROPIC_FALLBACK_MODEL", None)
                if not anthropic_model:
                    raise ValueError("ANTHROPIC_FALLBACK_MODEL is not configured")

                def _call_claude():
                    client = anth_pkg.Anthropic(api_key=anthropic_key)
                    return client.messages.create(
                        model=anthropic_model,
                        max_tokens=500,
                        system=system_prompt,
                        messages=[{"role": "user", "content": prompt_content}],
                    )

                response = run_with_timeout(_call_claude, timeout_seconds=timeout_sec)
                response_text = response.content[0].text.strip()
                parsed = _extract_json_object(response_text)
                if parsed is not None:
                    validated = schema_cls.model_validate(parsed)
                    ANTHROPIC_CIRCUIT.record_success()
                    out = validated.model_dump()
                    out["llm_provider_used"] = f"claude:{anthropic_model}"
                    out["fallback_triggered"] = True
                    out["match_tier"] = "tier2_claude"
                    return out
            except (json.JSONDecodeError, ValidationError, Exception) as anthropic_err:
                if _classify_provider_transient_error(anthropic_err):
                    ANTHROPIC_CIRCUIT.record_failure(cooldown_seconds=30.0)
                logger.warning("LLMOrchestrator Anthropic fallback error: %s", anthropic_err)

        # ── Tier 3: Deterministic LocalIntentParser (<100ms) ──
        t0 = time.perf_counter()
        local_res = LocalIntentParser.parse(transcript)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        local_res["llm_provider_used"] = "local_parser"
        local_res["fallback_triggered"] = True
        local_res.setdefault("match_tier", "tier3_local")
        local_res["local_parse_ms"] = round(elapsed_ms, 2)
        return local_res
