import re
from pathlib import Path
from unittest.mock import MagicMock, patch

from config import Config
from app.services.ai_orchestration import AIOrchestrationService, VoiceIntentSchema
from app.services.stt_client import STTClient


def test_no_hardcoded_model_ids_in_services_or_brain():
    """Verify services and brain read model IDs from Config, never hardcoded strings."""
    root = Path(__file__).resolve().parents[2]
    targets = [
        root / "app" / "services" / "ai_orchestration.py",
        root / "app" / "services" / "chat_gemini_client.py",
        root / "app" / "services" / "stt_client.py",
        root / "app" / "brain" / "generator.py",
    ]
    pattern = re.compile(r"(gemini-[a-z0-9.\-]+|claude-[a-z0-9.\-]+)")
    for path in targets:
        content = path.read_text(encoding="utf-8")
        hits = pattern.findall(content)
        assert not hits, f"Hardcoded model ID(s) {hits} found in {path}"


def test_ai_orchestration_uses_config_models_and_rejects_invalid_schema(monkeypatch):
    monkeypatch.setenv("VOICE_PIPELINE_MODE", "ai_first")

    bad_gemini_resp = MagicMock()
    bad_gemini_resp.text = '{"intent": "delete_database", "items": [], "confidence": 5.0}'

    good_claude_msg = MagicMock()
    good_claude_msg.content = [
        MagicMock(
            text='{"intent": "create_bill", "items": [{"raw_text": "sugar", "quantity": 2, "unit": "kg", "is_reference": false}], "customer_name": null, "payment_status": "paid", "confidence": 0.92, "needs_clarification": false}'
        )
    ]

    with patch.object(Config, "GEMINI_API_KEY", "valid_test_gemini_key"), \
         patch.object(Config, "GEMINI_EXTRACTION_MODEL", "cfg-gemini-primary"), \
         patch.object(Config, "GEMINI_EXTRACTION_FALLBACK_MODELS", []), \
         patch.object(Config, "ANTHROPIC_API_KEY", "valid_test_claude_key"), \
         patch.object(Config, "ANTHROPIC_FALLBACK_MODEL", "cfg-claude-haiku"), \
         patch("google.genai.Client") as mock_genai_cls, \
         patch("app.services.ai_orchestration.anthropic.Anthropic") as mock_anth_cls:

        mock_genai = MagicMock()
        mock_genai.models.generate_content.return_value = bad_gemini_resp
        mock_genai_cls.return_value = mock_genai

        mock_anth = MagicMock()
        mock_anth.messages.create.return_value = good_claude_msg
        mock_anth_cls.return_value = mock_anth

        res = AIOrchestrationService.understand_transcript("2 kilo sugar")

        assert res["intent"] == "create_bill"
        assert res["items"][0]["raw_text"] == "sugar"
        # Gemini called with configured model and Pydantic response_schema (no temperature reliance)
        g_kwargs = mock_genai.models.generate_content.call_args.kwargs
        assert g_kwargs["model"] == "cfg-gemini-primary"
        assert g_kwargs["config"].response_schema is VoiceIntentSchema
        # Claude called with configured fallback model after invalid Gemini schema rejection
        c_kwargs = mock_anth.messages.create.call_args.kwargs
        assert c_kwargs["model"] == "cfg-claude-haiku"


def test_ai_orchestration_falls_back_to_local_when_all_schemas_invalid(monkeypatch):
    monkeypatch.setenv("VOICE_PIPELINE_MODE", "ai_first")

    bad_resp = MagicMock()
    bad_resp.text = "not-valid-json"

    bad_claude = MagicMock()
    bad_claude.content = [MagicMock(text='{"intent": "create_bill", "items": [{"raw_text": "", "quantity": -1}], "confidence": 0.9}')]

    with patch.object(Config, "GEMINI_API_KEY", "valid_test_gemini_key"), \
         patch.object(Config, "GEMINI_EXTRACTION_MODEL", "cfg-gemini-primary"), \
         patch.object(Config, "GEMINI_EXTRACTION_FALLBACK_MODELS", []), \
         patch.object(Config, "ANTHROPIC_API_KEY", "valid_test_claude_key"), \
         patch("google.genai.Client") as mock_genai_cls, \
         patch("app.services.ai_orchestration.anthropic.Anthropic") as mock_anth_cls:

        mock_genai_cls.return_value.models.generate_content.return_value = bad_resp
        mock_anth_cls.return_value.messages.create.return_value = bad_claude

        res = AIOrchestrationService.understand_transcript("2 packet maggi")
        assert res["intent"] == "create_bill"
        assert res["items"][0]["raw_text"] == "maggi"


def test_stt_client_rejects_invalid_schema_response():
    sample_wav = b"RIFF" + b"\x00" * 40
    bad_resp = MagicMock()
    bad_resp.text = '{"transcript": "ok", "confidence": 2.5, "language_detected": "hi-IN"}'

    with patch.object(Config, "STT_PROVIDER", "gemini"), \
         patch.object(Config, "GEMINI_API_KEY", "valid_test_key"), \
         patch.object(Config, "GEMINI_STT_MODEL", "cfg-stt"), \
         patch.object(Config, "GEMINI_STT_FALLBACK_MODELS", []), \
         patch("google.genai.Client") as mock_client_cls:
        mock_client_cls.return_value.models.generate_content.return_value = bad_resp
        res = STTClient.transcribe_audio(sample_wav, filename="test.wav")
        assert res["error"] == "STT_UNAVAILABLE"


def test_config_defaults_use_ga_models_and_no_preview():
    root = Path(__file__).resolve().parents[2]
    cfg_src = (root / "config.py").read_text(encoding="utf-8")
    assert "-preview" not in cfg_src, "config.py must not default to *-preview models"
    assert "gemini-3.5-flash-lite" in cfg_src
    assert "gemini-3.8-flash" in cfg_src
    assert "gemini-3.6-flash" in cfg_src
    assert "claude-haiku-5-5" in cfg_src


def test_check_gemini_models_skips_cleanly_without_live_key(monkeypatch):
    from scripts import check_gemini_models

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with patch.object(Config, "GEMINI_API_KEY", "mock_key_for_dev"):
        assert check_gemini_models.main() == 0
    with patch.object(Config, "GEMINI_API_KEY", None):
        assert check_gemini_models.main() == 0
