from __future__ import annotations

from pathlib import Path
import pytest

from app import create_app
from app.extensions import db


@pytest.fixture
def app():
    app_obj = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    with app_obj.app_context():
        db.create_all()
        yield app_obj
        db.session.remove()
        db.drop_all()


def test_sw_precaches_app_shell_and_serves_offline_catalog_script(app):
    client = app.test_client()
    sw_res = client.get("/sw.js")
    assert sw_res.status_code == 200
    sw_body = sw_res.get_data(as_text=True)
    for asset in ("/static/js/chotu.js", "/static/js/offline_catalog.js", "/static/data/wake_aliases.json", "/manifest.json"):
        assert asset in sw_body
    assert "event.request.method !== 'GET'" in sw_body

    js_res = client.get("/static/js/offline_catalog.js")
    assert js_res.status_code == 200
    assert "OfflineCatalogCache" in js_res.get_data(as_text=True)


def test_index_html_has_disambiguation_chips_credit_badge_and_cache_clear():
    html = Path("app/templates/index.html").read_text(encoding="utf-8")
    assert "clarify-chip-btn" in html
    assert "draft-credit-warning-badge" in html
    assert "/static/js/offline_catalog.js" in html
    assert "OfflineCatalogCache.clearCatalogCache()" in html
    assert "logoutActiveSession()" in html
