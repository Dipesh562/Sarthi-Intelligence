from unittest.mock import patch, MagicMock
import pytest
from app import create_app
from app.extensions import db
from app.services.sarvam_tts_client import SarvamTTSClient
from config import Config

@pytest.fixture
def app():
    app = create_app({'TESTING': True, 'SQLALCHEMY_DATABASE_URI': 'sqlite:///:memory:'})
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()

@pytest.fixture
def client(app):
    return app.test_client()

def setup_function():
    SarvamTTSClient.clear_cache()

def teardown_function():
    SarvamTTSClient.clear_cache()

def test_clean_text_for_speech():
    # Markdown symbols stripped
    raw = "### Bill Summary: **2 packet** oil for ₹290! `total`"
    cleaned = SarvamTTSClient.clean_text_for_speech(raw)
    assert "**" not in cleaned
    assert "###" not in cleaned
    assert "`" not in cleaned
    assert "290 rupees" in cleaned

    # Empty text
    assert SarvamTTSClient.clean_text_for_speech("") == ""
    assert SarvamTTSClient.clean_text_for_speech("   ") == ""

def test_normalize_language_code():
    assert SarvamTTSClient.normalize_language_code("hi") == "hi-IN"
    assert SarvamTTSClient.normalize_language_code("hi-IN") == "hi-IN"
    assert SarvamTTSClient.normalize_language_code("mr") == "mr-IN"
    assert SarvamTTSClient.normalize_language_code("mr-IN") == "mr-IN"
    assert SarvamTTSClient.normalize_language_code("en") == "en-IN"
    assert SarvamTTSClient.normalize_language_code("en-IN") == "en-IN"
    assert SarvamTTSClient.normalize_language_code(None) == "hi-IN"
    assert SarvamTTSClient.normalize_language_code("unknown") == "hi-IN"

def test_synthesize_speech_missing_api_key(monkeypatch):
    monkeypatch.setattr(Config, "SARVAM_API_KEY", None)
    monkeypatch.delenv("SARVAM_API_KEY", raising=False)
    res = SarvamTTSClient.synthesize_speech("Haan sir!")
    assert res["status"] == "fallback"
    assert res["audio_base64"] is None
    assert res["fallback"] == "native_speech_synthesis"


def test_synthesize_speech_empty_text():
    res = SarvamTTSClient.synthesize_speech("")
    assert res["status"] == "error"
    assert res["audio_base64"] is None

def test_synthesize_speech_success_and_cache(monkeypatch):
    monkeypatch.setattr(Config, "SARVAM_API_KEY", "valid_sarvam_test_key_123")
    monkeypatch.setattr(Config, "SARVAM_TTS_SPEAKER", "aayan")
    monkeypatch.setattr(Config, "SARVAM_TTS_MODEL", "bulbul:v4-flash")

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "request_id": "test_req_1",
        "audios": ["b64_mock_audio_sample_bytes"]
    }

    with patch("requests.post", return_value=mock_resp) as mock_post:
        res1 = SarvamTTSClient.synthesize_speech("Haan sir!", language_code="hi-IN")
        assert res1["status"] == "success"
        assert res1["audio_base64"] == "b64_mock_audio_sample_bytes"
        assert res1["speaker"] == "aayan"
        assert res1["model"] == "bulbul:v4-flash"
        assert res1["cached"] is False
        assert mock_post.call_count == 1

        # Second call with identical input should hit in-memory LRU cache
        res2 = SarvamTTSClient.synthesize_speech("Haan sir!", language_code="hi-IN")
        assert res2["status"] == "success"
        assert res2["audio_base64"] == "b64_mock_audio_sample_bytes"
        assert res2["speaker"] == "aayan"
        assert res2["cached"] is True
        # mock_post should still only have been called once
        assert mock_post.call_count == 1

def test_synthesize_speech_http_error_graceful_fallback(monkeypatch):
    monkeypatch.setattr(Config, "SARVAM_API_KEY", "valid_sarvam_test_key_123")

    mock_resp = MagicMock()
    mock_resp.status_code = 500
    mock_resp.text = "Internal Server Error"

    with patch("requests.post", return_value=mock_resp):
        res = SarvamTTSClient.synthesize_speech("Cancel kar diya.")
        assert res["status"] == "fallback"
        assert res["audio_base64"] is None
        assert res["fallback"] == "native_speech_synthesis"

def test_tts_route_unauthenticated(client):
    res = client.post('/api/v1/voice/tts', json={"text": "Haan sir"})
    # Login required returns 302 redirect or 401
    assert res.status_code in [302, 401]

def test_tts_route_authenticated(client, monkeypatch):
    # Register owner
    client.post('/api/v1/auth/register_owner', json={
        "store_name": "Kothrud Store",
        "name": "Suresh",
        "phone": "9999988888",
        "password": "pass"
    })

    # Empty text -> 400
    res_empty = client.post('/api/v1/voice/tts', json={"text": "   "})
    assert res_empty.status_code == 400
    assert res_empty.get_json()["status"] == "error"

    # Missing API key -> 200 with fallback status
    monkeypatch.setattr(Config, "SARVAM_API_KEY", None)
    monkeypatch.delenv("SARVAM_API_KEY", raising=False)
    res_missing = client.post('/api/v1/voice/tts', json={"text": "Haan sir!"})
    assert res_missing.status_code == 200
    data_missing = res_missing.get_json()
    assert data_missing["status"] == "fallback"
    assert data_missing["fallback"] == "native_speech_synthesis"

    # Mocked success -> 200 with audio_base64 and speaker aayan
    monkeypatch.setattr(Config, "SARVAM_API_KEY", "test_key")
    monkeypatch.setenv("SARVAM_API_KEY", "test_key")

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "audios": ["mock_tts_aayan_audio"]
    }
    with patch("requests.post", return_value=mock_resp):
        res_ok = client.post('/api/v1/voice/tts', json={
            "text": "Stock update ho gaya",
            "language_code": "hi-IN",
            "speaker": "aayan"
        })
        assert res_ok.status_code == 200
        data_ok = res_ok.get_json()
        assert data_ok["status"] == "success"
        assert data_ok["audio_base64"] == "mock_tts_aayan_audio"
        assert data_ok["speaker"] == "aayan"

def test_synthesize_speech_custom_pace_for_readback_and_clarification(monkeypatch):
    monkeypatch.setattr(Config, "SARVAM_API_KEY", "valid_sarvam_test_key_123")
    monkeypatch.setattr(Config, "SARVAM_TTS_SPEAKER", "aayan")

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "audios": ["b64_fast_pace_audio"]
    }

    with patch("requests.post", return_value=mock_resp) as mock_post:
        res = SarvamTTSClient.synthesize_speech(
            text="Bill read-back: 2 kg sugar for 90 rupees. Please confirm.",
            language_code="hi-IN",
            pace=1.25
        )
        assert res["status"] == "success"
        assert res["audio_base64"] == "b64_fast_pace_audio"
        mock_post.assert_called_once()
        _, kwargs = mock_post.call_args
        payload = kwargs.get("json", {})
        assert payload.get("pace") == 1.25
        assert payload.get("speaker") == "aayan"

def test_tts_route_pace_parameter(client, monkeypatch):
    client.post('/api/v1/auth/register_owner', json={
        "store_name": "Pace Test Store",
        "name": "Ramesh",
        "phone": "9876543210",
        "password": "pass"
    })

    with patch.object(SarvamTTSClient, 'synthesize_speech', return_value={
        "status": "success",
        "audio_base64": "mock_pace_audio",
        "mime_type": "audio/mp3",
        "speaker": "aayan"
    }) as mock_synth:
        res = client.post('/api/v1/voice/tts', json={
            "text": "Which product did you mean?",
            "pace": 1.25
        })
        assert res.status_code == 200
        mock_synth.assert_called_once_with(
            text="Which product did you mean?",
            language_code="hi-IN",
            speaker=None,
            model=None,
            pace=1.25
        )
