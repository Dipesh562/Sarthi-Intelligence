from __future__ import annotations

from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest
import requests

from app import create_app
from app.extensions import db
from app.models import OwnerStore, Product, ProductSynonym, Store, Transaction, TransactionItem, User
from app.services.stt_client import (
    GeminiSTTProvider,
    SarvamSaarasProvider,
    STTClient,
    STTProvider,
    get_store_stt_vocabulary,
)
from config import Config
from scripts.eval_stt_ab import evaluate_stt_ab_cases, project_monthly_cost_inr


@pytest.fixture
def app():
    app_obj = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    with app_obj.app_context():
        db.create_all()
        yield app_obj
        db.session.remove()
        db.drop_all()


def test_store_vocabulary_caps_50_terms_64_chars_sorted_by_velocity(app):
    store = Store(name="Vocab Store")
    db.session.add(store)
    db.session.flush()
    owner = User(store_id=store.store_id, name="Owner", phone="9666666666", password_hash="h", role="owner")
    db.session.add(owner)
    db.session.flush()

    products = []
    for idx in range(55):
        long_prefix = "Ultra Premium Extra Long Kirana Product Name Number " if idx == 0 else "Item "
        p = Product(
            store_id=store.store_id,
            name=f"{long_prefix}{idx:02d}",
            normalized_name=f"item {idx:02d}",
            unit="packet",
            price=Decimal("20.00"),
        )
        products.append(p)
    db.session.add_all(products)
    db.session.flush()

    # Give SKU #10 highest velocity so it sorts first
    txn = Transaction(store_id=store.store_id, total=Decimal("400.00"), payment_status="paid", invoice_number="INV-VOC-1", created_by_user_id=owner.user_id)
    db.session.add(txn)
    db.session.flush()
    db.session.add(TransactionItem(txn_id=txn.txn_id, product_id=products[10].product_id, quantity=Decimal("25"), unit_price=Decimal("20.00"), line_total=Decimal("500.00")))
    db.session.add(ProductSynonym(store_id=store.store_id, term="confirmed alias", maps_to_product_id=products[0].product_id, evidence_count=2, is_auto_learned=False))
    db.session.commit()

    vocab = get_store_stt_vocabulary(store.store_id)
    assert len(vocab) <= 50
    assert vocab[0] == "Item 10"
    assert all(len(t) <= 64 for t in vocab)


def test_fair_vocabulary_parity_between_gemini_and_sarvam(app):
    vocab = ["Madhur Sugar 1kg", "Fortune Refined Oil 1L", "tata salt"]
    sample_wav = b"RIFF" + b"\x00" * 40

    with patch.object(Config, "GEMINI_API_KEY", "valid_gemini_key"), \
         patch.object(Config, "GEMINI_STT_MODEL", "cfg-stt-model"), \
         patch.object(Config, "GEMINI_STT_FALLBACK_MODELS", []), \
         patch.object(Config, "SARVAM_API_KEY", "valid_sarvam_key"), \
         patch("google.genai.Client") as mock_genai_cls, \
         patch("app.services.stt_client.requests.post") as mock_post:

        mock_genai_cls.return_value.models.generate_content.return_value = MagicMock(
            text='{"transcript": "2 kilo sugar", "confidence": 0.94, "language_detected": "hi-IN"}'
        )
        mock_resp = MagicMock(status_code=200)
        mock_resp.json.return_value = {"transcript": "2 kilo sugar", "confidence": 0.95, "language_code": "hi-IN"}
        mock_post.return_value = mock_resp

        g_res = GeminiSTTProvider().transcribe(sample_wav, filename="clip.wav", vocabulary=vocab)
        s_res = SarvamSaarasProvider().transcribe(sample_wav, filename="clip.wav", vocabulary=vocab)

        # Identical vocabulary passed to BOTH arms
        assert g_res["keyterms_used"] == s_res["keyterms_used"] == vocab
        g_prompt = mock_genai_cls.return_value.models.generate_content.call_args.kwargs["contents"][1]
        for term in vocab:
            assert term in g_prompt
            assert term in mock_post.call_args.kwargs["data"]["keyterms"]


def test_sarvam_timeout_falls_back_gracefully_and_signals_webspeech():
    sample_wav = b"RIFF" + b"\x00" * 40

    with patch.object(Config, "STT_PROVIDER", "sarvam"), \
         patch.object(Config, "SARVAM_API_KEY", "valid_sarvam_key"), \
         patch.object(Config, "GEMINI_API_KEY", "mock_key_for_dev"), \
         patch("app.services.stt_client.requests.post", side_effect=requests.Timeout("Sarvam STT timeout")):

        res = STTClient.transcribe_audio(sample_wav, filename="clip.webm", vocabulary=["Sugar"])
        assert res["error"] == "STT_UNAVAILABLE"
        assert res["fallback_to_web_speech"] is True
        assert res["confidence"] == 0.0


def test_eval_stt_ab_harness_computes_metrics_and_projections(app):
    store = Store(name="AB Eval Store")
    db.session.add(store)
    db.session.flush()
    p = Product(store_id=store.store_id, name="Madhur Sugar 1kg", normalized_name="madhur sugar 1kg", unit="kg", price=Decimal("45.00"))
    db.session.add(p)
    db.session.commit()

    class _MockProvider(STTProvider):
        def __init__(self, name, transcript):
            self.name = name
            self._t = transcript
            self.seen_vocabs = []

        def transcribe(self, audio_bytes, *, filename=None, language_hint=None, vocabulary=None):
            self.seen_vocabs.append(vocabulary)
            return {"transcript": self._t, "confidence": 0.95, "language_detected": "hi-IN"}

    vocab = get_store_stt_vocabulary(store.store_id)
    g_mock = _MockProvider("gemini", "2 kilo sugr")
    s_mock = _MockProvider("sarvam", "2 kilo madhur sugar")

    cases = [
        {"audio_bytes": b"RIFF\x00\x00\x00\x00WAVE", "expected_transcript": "2 kilo madhur sugar", "expected_product_id": p.product_id}
    ]
    report = evaluate_stt_ab_cases(
        cases,
        store_id=store.store_id,
        vocabulary=vocab,
        providers={"gemini": g_mock, "sarvam": s_mock},
        cost_per_100_cmds_inr={"gemini": Decimal("1.50"), "sarvam": Decimal("3.00")},
    )
    assert g_mock.seen_vocabs == s_mock.seen_vocabs == [vocab]
    assert report["arms"]["sarvam"]["product_top1_accuracy"] == 1.0
    assert report["arms"]["sarvam"]["item_error_rate"] == 0.0
    assert report["arms"]["sarvam"]["monthly_projections"] == project_monthly_cost_inr(Decimal("3.00"))


def test_default_stt_config_uses_sarvam_and_prefers_server_stt():
    assert Config.STT_PROVIDER == "sarvam"
    assert Config.PREFER_SERVER_STT is True


def test_index_renders_sarvam_primary_stt_flags(app):
    client = app.test_client()
    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert 'const SERVER_STT_PROVIDER = "sarvam";' in html
    assert "const PREFER_SERVER_STT = true;" in html


def test_voice_transcribe_endpoint_uses_sarvam_by_default_and_passes_vocab(app):
    store = Store(name="Sarvam Route Store")
    db.session.add(store)
    db.session.flush()
    owner = User(store_id=store.store_id, name="Owner", phone="9777777777", password_hash="h", role="owner")
    db.session.add(owner)
    db.session.flush()
    db.session.add(OwnerStore(owner_id=owner.user_id, store_id=store.store_id))
    db.session.add(
        Product(
            store_id=store.store_id,
            name="Fortune Oil 1L",
            normalized_name="fortune oil 1l",
            unit="bottle",
            price=Decimal("150.00"),
        )
    )
    db.session.commit()

    client = app.test_client()
    with client.session_transaction() as sess:
        sess["_user_id"] = str(owner.user_id)

    mock_resp = MagicMock(status_code=200)
    mock_resp.json.return_value = {
        "transcript": "1 fortune oil dena",
        "confidence": 0.93,
        "language_code": "hi-IN",
    }

    with patch.object(Config, "STT_PROVIDER", "sarvam"), \
         patch.object(Config, "SARVAM_API_KEY", "valid_sarvam_key"), \
         patch("app.services.stt_client.requests.post", return_value=mock_resp) as mock_post:
        import io
        resp = client.post(
            "/api/v1/voice/transcribe",
            data={"audio": (io.BytesIO(b"OggS" + b"\x00" * 40), "recording.ogg"), "language_hint": "hi-IN"},
            content_type="multipart/form-data",
        )
        assert resp.status_code == 200
        body = resp.get_json()
        assert body["stt_provider"] == "sarvam"
        assert body["transcript"] == "1 fortune oil dena"
        assert "Fortune Oil 1L" in mock_post.call_args.kwargs["data"]["keyterms"]


def test_voice_transcribe_surfaces_webspeech_fallback_when_server_stt_unavailable(app):
    store = Store(name="Fallback Route Store")
    db.session.add(store)
    db.session.flush()
    owner = User(store_id=store.store_id, name="Owner", phone="9777777778", password_hash="h", role="owner")
    db.session.add(owner)
    db.session.flush()
    db.session.add(OwnerStore(owner_id=owner.user_id, store_id=store.store_id))
    db.session.commit()

    client = app.test_client()
    with client.session_transaction() as sess:
        sess["_user_id"] = str(owner.user_id)

    with patch.object(Config, "STT_PROVIDER", "sarvam"), \
         patch.object(Config, "SARVAM_API_KEY", "valid_sarvam_key"), \
         patch.object(Config, "GEMINI_API_KEY", "mock_key_for_dev"), \
         patch("app.services.stt_client.requests.post", side_effect=requests.Timeout("Sarvam down")):
        import io
        resp = client.post(
            "/api/v1/voice/transcribe",
            data={"audio": (io.BytesIO(b"RIFF" + b"\x00" * 40), "recording.webm"), "language_hint": "hi-IN"},
            content_type="multipart/form-data",
        )
        assert resp.status_code == 422
        body = resp.get_json()
        assert body["fallback_to_web_speech"] is True
        assert body["error"]["code"] == "STT_UNAVAILABLE"
