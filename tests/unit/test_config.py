import importlib.util
from pathlib import Path
import pytest
from app import create_app


def _load_fresh_config():
    cfg_path = Path(__file__).resolve().parents[2] / "config.py"
    spec = importlib.util.spec_from_file_location("_isolated_config_test", cfg_path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod.Config


def test_production_rejects_sqlite_or_missing_database_url():
    with pytest.raises(RuntimeError, match="non-SQLite DATABASE_URL"):
        create_app(
            {
                "FLASK_ENV": "production",
                "TESTING": False,
                "SQLALCHEMY_DATABASE_URI": "sqlite:///vyapar_saarthi_dev.db",
                "SECRET_KEY": "x" * 40,
            }
        )


def test_production_rejects_default_or_short_secret_key():
    with pytest.raises(RuntimeError, match="strong SECRET_KEY"):
        create_app(
            {
                "FLASK_ENV": "production",
                "TESTING": False,
                "SQLALCHEMY_DATABASE_URI": "postgresql://user:pass@localhost:5432/sarthi",
                "SECRET_KEY": "dev-secret-key-change-in-production",
            }
        )

    with pytest.raises(RuntimeError, match="strong SECRET_KEY"):
        create_app(
            {
                "FLASK_ENV": "production",
                "TESTING": False,
                "SQLALCHEMY_DATABASE_URI": "postgresql://user:pass@localhost:5432/sarthi",
                "SECRET_KEY": "too-short",
            }
        )


def test_non_sqlite_db_failure_does_not_fall_back_to_sqlite():
    with pytest.raises(Exception):
        create_app(
            {
                "FLASK_ENV": "production",
                "TESTING": False,
                "SQLALCHEMY_DATABASE_URI": "postgresql://bad:bad@127.0.0.1:1/nonexistent",
                "SECRET_KEY": "s" * 40,
            }
        )


def test_max_content_length_enforced_at_5mb():
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    assert app.config["MAX_CONTENT_LENGTH"] == 5 * 1024 * 1024

    client = app.test_client()
    oversized = b"a" * (5 * 1024 * 1024 + 64)
    res = client.post("/api/v1/auth/login", data=oversized, content_type="application/json")
    assert res.status_code == 413
    assert res.get_json()["error"]["code"] == "PAYLOAD_TOO_LARGE"


def test_config_production_cookie_secure_and_pool_pre_ping(monkeypatch):
    monkeypatch.setenv("FLASK_ENV", "production")
    monkeypatch.setenv("DATABASE_URL", "postgres://user:pass@localhost:5432/db")
    isolated_cfg = _load_fresh_config()
    assert isolated_cfg.SESSION_COOKIE_SECURE is True
    assert isolated_cfg.SQLALCHEMY_DATABASE_URI.startswith("postgresql://")
    assert isolated_cfg.SQLALCHEMY_ENGINE_OPTIONS.get("pool_pre_ping") is True
