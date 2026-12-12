import json
import logging
import sys
import types
from unittest.mock import MagicMock

from app import create_app
from app.extensions import db
from app.middleware.logging_middleware import JsonLogFormatter


def test_request_id_generated_and_echoed_with_structured_json_logs(caplog):
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:", "STRUCTURED_LOGGING": True})
    with app.app_context():
        db.create_all()

    client = app.test_client()

    with caplog.at_level(logging.INFO, logger="sarthi.http"):
        resp1 = client.get("/health")
        assert resp1.status_code == 200
        req_id_1 = resp1.headers.get("X-Request-ID")
        assert req_id_1 and len(req_id_1) >= 16

        resp2 = client.get("/health", headers={"X-Request-ID": "custom-req-123"})
        assert resp2.status_code == 200
        assert resp2.headers.get("X-Request-ID") == "custom-req-123"

    http_records = [r for r in caplog.records if r.name == "sarthi.http"]
    assert len(http_records) >= 2

    formatter = JsonLogFormatter()
    parsed = json.loads(formatter.format(http_records[-1]))
    assert parsed["request_id"] == "custom-req-123"
    assert parsed["method"] == "GET"
    assert parsed["path"] == "/health"
    assert parsed["status_code"] == 200
    assert isinstance(parsed["latency_ms"], (int, float))
    assert "store_id" in parsed and "user_id" in parsed
    assert "phone" not in parsed and "password" not in parsed


def test_sentry_init_disables_default_pii(monkeypatch):
    monkeypatch.setenv("SENTRY_DSN", "https://examplePublicKey@o0.ingest.sentry.io/0")
    monkeypatch.setenv("FLASK_ENV", "production")
    monkeypatch.setenv("APP_RELEASE", "v0.1.0-test")

    mock_sentry = types.ModuleType("sentry_sdk")
    mock_sentry.init = MagicMock()
    mock_integrations = types.ModuleType("sentry_sdk.integrations")
    mock_flask_int = types.ModuleType("sentry_sdk.integrations.flask")
    mock_flask_int.FlaskIntegration = MagicMock(return_value="flask_int")

    monkeypatch.setitem(sys.modules, "sentry_sdk", mock_sentry)
    monkeypatch.setitem(sys.modules, "sentry_sdk.integrations", mock_integrations)
    monkeypatch.setitem(sys.modules, "sentry_sdk.integrations.flask", mock_flask_int)

    create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    assert mock_sentry.init.called
    kwargs = mock_sentry.init.call_args.kwargs
    assert kwargs["send_default_pii"] is False
    assert kwargs["environment"] == "production"
    assert kwargs["release"] == "v0.1.0-test"
