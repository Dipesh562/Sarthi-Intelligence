import pytest
from unittest.mock import MagicMock, patch
from app.services.stt_client import STTClient
from config import Config

def test_stt_uses_configured_model():
    """Verify STTClient tries configured model and does not use hardcoded deprecated models."""
    sample_wav = b"RIFF" + b"\x00" * 40
    fake_response = MagicMock()
    fake_response.text = '{"transcript": "ek packet surf excel", "confidence": 0.95, "language_detected": "hi-IN"}'

    with patch.object(Config, 'STT_PROVIDER', 'gemini'), \
         patch.object(Config, 'GEMINI_API_KEY', 'valid_test_api_key'), \
         patch.object(Config, 'GEMINI_STT_MODEL', 'custom-gemini-model'), \
         patch('google.genai.Client') as mock_client_cls:
        
        mock_client = MagicMock()
        mock_client_cls.return_value = mock_client
        mock_client.models.generate_content.return_value = fake_response

        res = STTClient.transcribe_audio(sample_wav, filename="test.wav", language_hint="hi-IN")
        
        assert res["transcript"] == "ek packet surf excel"
        assert res["confidence"] == 0.95
        assert res["language_detected"] == "hi-IN"
        
        # Verify generate_content was called with custom-gemini-model
        assert mock_client.models.generate_content.called
        call_kwargs = mock_client.models.generate_content.call_args.kwargs
        assert call_kwargs["model"] == "custom-gemini-model"

def test_stt_model_fallback_on_first_failure():
    """Verify STTClient falls back to modern flash models if first candidate fails."""
    sample_wav = b"RIFF" + b"\x00" * 40
    fake_response = MagicMock()
    fake_response.text = '{"transcript": "namaste", "confidence": 0.98, "language_detected": "hi-IN"}'

    with patch.object(Config, 'STT_PROVIDER', 'gemini'), \
         patch.object(Config, 'GEMINI_API_KEY', 'valid_test_api_key'), \
         patch.object(Config, 'GEMINI_STT_MODEL', 'failing-primary-model'), \
         patch('google.genai.Client') as mock_client_cls:
        
        mock_client = MagicMock()
        mock_client_cls.return_value = mock_client
        
        # First call fails, second succeeds
        mock_client.models.generate_content.side_effect = [
            Exception("Model not found or rate limit"),
            fake_response
        ]

        res = STTClient.transcribe_audio(sample_wav, filename="test.wav", language_hint="hi-IN")
        
        assert res["transcript"] == "namaste"
        assert mock_client.models.generate_content.call_count == 2
        first_call = mock_client.models.generate_content.call_args_list[0].kwargs["model"]
        second_call = mock_client.models.generate_content.call_args_list[1].kwargs["model"]
        assert first_call == "failing-primary-model"
        assert second_call == "gemini-2.5-flash"
