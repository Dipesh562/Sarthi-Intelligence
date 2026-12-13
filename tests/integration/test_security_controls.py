from __future__ import annotations

import io

import pytest

from app import create_app
from app.extensions import db


@pytest.fixture
def sec_app(tmp_path):
    db_file = tmp_path / "sec_controls.db"
    uri = f"sqlite:///{db_file.as_posix()}"
    app_obj = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": uri})
    with app_obj.app_context():
        db.create_all()
        yield app_obj
        db.session.remove()
        db.drop_all()


def test_login_rate_limit_persists_across_workers_and_clears_on_success(sec_app):
    c1 = sec_app.test_client()
    c1.post(
        "/api/v1/auth/register_owner",
        json={"store_name": "Sec Store", "name": "Owner", "phone": "9666600001", "password": "right"},
    )
    c1.post("/api/v1/auth/logout")

    # 5 bad logins return 401
    for _ in range(5):
        r = c1.post("/api/v1/auth/login", json={"phone": "9666600001", "password": "wrong"})
        assert r.status_code == 401

    # 6th attempt even from a SECOND app instance returns 429 RATE_LIMIT_EXCEEDED
    app_worker2 = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": sec_app.config["SQLALCHEMY_DATABASE_URI"]})
    c2 = app_worker2.test_client()
    r6 = c2.post("/api/v1/auth/login", json={"phone": "9666600001", "password": "right"})
    assert r6.status_code == 429
    assert r6.get_json()["error"]["code"] == "RATE_LIMIT_EXCEEDED"
    assert r6.headers.get("Retry-After") is not None


def test_csv_invalid_utf8_and_empty_file_sanitized(sec_app):
    c = sec_app.test_client()
    c.post(
        "/api/v1/auth/register_owner",
        json={"store_name": "CSV Store", "name": "Owner", "phone": "9777700002", "password": "pass"},
    )

    bad_utf8 = c.post(
        "/api/v1/products/import/preview",
        data={"file": (io.BytesIO(b"\xff\xfe\x00\x00"), "bad.csv")},
        content_type="multipart/form-data",
    )
    assert bad_utf8.status_code == 400
    assert bad_utf8.get_json()["error"]["code"] == "INVALID_CSV"

    empty_csv = c.post(
        "/api/v1/products/import/preview",
        data={"file": (io.BytesIO(b""), "empty.csv")},
        content_type="multipart/form-data",
    )
    assert empty_csv.status_code == 400
    assert empty_csv.get_json()["error"]["code"] == "INVALID_CSV"


def test_upload_over_5mb_rejected_with_413(sec_app):
    c = sec_app.test_client()
    c.post(
        "/api/v1/auth/register_owner",
        json={"store_name": "Size Store", "name": "Owner", "phone": "9888800003", "password": "pass"},
    )
    oversize_payload = b"a" * (5 * 1024 * 1024 + 512)
    resp = c.post(
        "/api/v1/products/import/preview",
        data={"file": (io.BytesIO(oversize_payload), "big.csv")},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 413
    assert resp.get_json()["error"]["code"] == "PAYLOAD_TOO_LARGE"


def test_csrf_protection_when_enabled():
    csrf_app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "ENABLE_CSRF": True,
        }
    )
    with csrf_app.app_context():
        db.create_all()

    c = csrf_app.test_client()
    reg = c.post(
        "/api/v1/auth/register_owner",
        json={"store_name": "CSRF Shop", "name": "Owner", "phone": "9999900004", "password": "pass"},
    )
    assert reg.status_code == 201
    token = reg.get_json()["csrf_token"]

    # Mutating without X-CSRFToken fails with 403 CSRF_FAILED
    no_tok = c.post(
        "/api/v1/products",
        json={"name": "Milk", "unit": "litre", "price": "60.00"},
    )
    assert no_tok.status_code == 403
    assert no_tok.get_json()["error"]["code"] == "CSRF_FAILED"

    # With valid X-CSRFToken succeeds
    with_tok = c.post(
        "/api/v1/products",
        json={"name": "Milk", "unit": "litre", "price": "60.00"},
        headers={"X-CSRFToken": token},
    )
    assert with_tok.status_code == 201
