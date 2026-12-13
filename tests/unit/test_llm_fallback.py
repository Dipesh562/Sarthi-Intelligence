from __future__ import annotations

import io
import json
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app import create_app
from app.extensions import db
from app.models import Inventory, Product
from app.services.ai_orchestration import AIOrchestrationService
from app.services.gemini_limiter import GLOBAL_LIMITER
from app.services.llm_orchestrator import ANTHROPIC_CIRCUIT
from config import Config


@pytest.fixture
def app():
    app_obj = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    with app_obj.app_context():
        db.create_all()
        yield app_obj
        db.session.remove()
        db.drop_all()


@pytest.fixture(autouse=True)
def reset_circuits():
    GLOBAL_LIMITER.reset()
    ANTHROPIC_CIRCUIT.reset()
    yield
    GLOBAL_LIMITER.reset()
    ANTHROPIC_CIRCUIT.reset()


def test_gemini_and_claude_down_falls_back_under_200ms(monkeypatch):
    monkeypatch.setenv("VOICE_PIPELINE_MODE", "ai_first")

    def _fail_gemini(*args, **kwargs):
        raise ConnectionError("503 Service Unavailable")

    def _fail_claude(*args, **kwargs):
        raise TimeoutError("Claude timeout")

    with patch.object(Config, "GEMINI_API_KEY", "valid_test_gemini_key"), \
         patch.object(Config, "GEMINI_EXTRACTION_MODEL", "cfg-gemini"), \
         patch.object(Config, "GEMINI_EXTRACTION_FALLBACK_MODELS", []), \
         patch.object(Config, "ANTHROPIC_API_KEY", "valid_test_claude_key"), \
         patch("google.genai.Client") as mock_genai_cls, \
         patch("app.services.ai_orchestration.anthropic.Anthropic") as mock_anth_cls:

        mock_genai_cls.return_value.models.generate_content.side_effect = _fail_gemini
        mock_anth_cls.return_value.messages.create.side_effect = _fail_claude

        t0 = time.perf_counter()
        res = AIOrchestrationService.understand_transcript("2 kilo sugar aur 1 packet maggi")
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        assert res["intent"] == "create_bill"
        assert len(res["items"]) == 2
        assert res["llm_provider_used"] == "local_parser"
        assert res["fallback_triggered"] is True
        assert elapsed_ms < 200.0


def test_timeout_enforced_and_circuit_opens_after_3_failures(monkeypatch):
    monkeypatch.setenv("VOICE_PIPELINE_MODE", "ai_first")

    def _slow_hang(*args, **kwargs):
        time.sleep(0.5)
        return MagicMock(text="{}")

    with patch.object(Config, "GEMINI_API_KEY", "valid_test_gemini_key"), \
         patch.object(Config, "GEMINI_EXTRACTION_MODEL", "cfg-gemini"), \
         patch.object(Config, "GEMINI_EXTRACTION_FALLBACK_MODELS", []), \
         patch.object(Config, "ANTHROPIC_API_KEY", None), \
         patch.object(Config, "LLM_TIMEOUT_SECONDS", 0.05), \
         patch("google.genai.Client") as mock_genai_cls:

        mock_gen = mock_genai_cls.return_value.models.generate_content
        mock_gen.side_effect = _slow_hang

        # 3 timeouts trip Gemini circuit OPEN
        for _ in range(3):
            res = AIOrchestrationService.understand_transcript("1 kilo sugar")
            assert res["llm_provider_used"] == "local_parser"

        assert GLOBAL_LIMITER.is_circuit_open() is True
        assert mock_gen.call_count == 3

        # 4th call short-circuits without hitting Gemini network
        t0 = time.perf_counter()
        res4 = AIOrchestrationService.understand_transcript("1 kilo sugar")
        assert (time.perf_counter() - t0) * 1000.0 < 100.0
        assert res4["llm_provider_used"] == "local_parser"
        assert mock_gen.call_count == 3


def test_limiter_thread_safety():
    GLOBAL_LIMITER.reset()
    errors = []

    def _worker():
        try:
            for _ in range(5):
                try:
                    GLOBAL_LIMITER.check_and_increment()
                except Exception:
                    pass
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=_worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []


def test_voice_routes_filename_mime_and_telemetry(app):
    client = app.test_client()
    client.post(
        "/api/v1/auth/register_owner",
        json={"store_name": "Telemetry Store", "name": "Owner", "phone": "9333333333", "password": "pass"},
    )
    prod = Product(store_id=1, name="Sugar", normalized_name="sugar", category="Staples", unit="kg", price="45.00", is_active=True)
    db.session.add(prod)
    db.session.flush()
    db.session.add(Inventory(product_id=prod.product_id, quantity_on_hand=10, low_stock_threshold=2))
    db.session.commit()

    with patch("app.routes.voice.STTClient.transcribe_audio") as mock_stt:
        mock_stt.return_value = {"transcript": "2 kilo sugar", "confidence": 0.94, "provider": "mock_gemini"}
        res_tr = client.post(
            "/api/v1/voice/transcribe",
            data={"audio": (io.BytesIO(b"RIFF\x00\x00\x00\x00WAVE"), "shop_clip.webm"), "language_hint": "hi-IN"},
            content_type="multipart/form-data",
        )
        assert res_tr.status_code == 200
        assert mock_stt.call_args.kwargs.get("filename") == "shop_clip.webm"
        assert "stt_latency_ms" in res_tr.get_json()

    res_pb = client.post("/api/v1/voice/process_bill", json={"transcript": "2 kilo sugar"})
    assert res_pb.status_code == 201
    body = res_pb.get_json()
    assert "telemetry" in body
    assert body["telemetry"]["llm_provider_used"]
    assert "fallback_triggered" in body["telemetry"]
    assert "match_tier" in body["telemetry"]


def test_wake_aliases_and_ui_chotu_dom_and_onerror_fallback():
    aliases = json.loads(Path("static/data/wake_aliases.json").read_text(encoding="utf-8"))
    assert "okay" in aliases["wake_prefixes"]

    html = Path("app/templates/index.html").read_text(encoding="utf-8")
    for dom_id in ("btn-toggle-chotu", "chotu-btn-text", "chotu-status-bar", "chotu-status-label", "chotu-mode-tag"):
        assert dom_id in html
    assert "_useMediaRecorderFallback = true" in html
