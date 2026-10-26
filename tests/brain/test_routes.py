import pytest
from unittest.mock import patch
from app import create_app
from app.extensions import db
from app.models import Store, User, Product, Inventory, Transaction

from sqlalchemy.pool import StaticPool

@pytest.fixture
def disabled_client():
    app = create_app({
        'TESTING': True,
        'SQLALCHEMY_DATABASE_URI': 'sqlite:///:memory:',
        'SQLALCHEMY_ENGINE_OPTIONS': {
            'poolclass': StaticPool,
            'connect_args': {'check_same_thread': False}
        },
        'BRAIN_ENABLED': False
    })
    with app.app_context():
        db.create_all()
        yield app.test_client()
        db.session.remove()
        db.drop_all()

@pytest.fixture
def enabled_client():
    app = create_app({
        'TESTING': True,
        'SQLALCHEMY_DATABASE_URI': 'sqlite:///:memory:',
        'SQLALCHEMY_ENGINE_OPTIONS': {
            'poolclass': StaticPool,
            'connect_args': {'check_same_thread': False}
        },
        'BRAIN_ENABLED': True
    })
    with app.app_context():
        db.create_all()
        yield app.test_client()
        db.session.remove()
        db.drop_all()

def test_feature_flag_disabled(disabled_client):
    # When BRAIN_ENABLED is False, endpoints return 404
    res = disabled_client.post('/api/v1/brain/sql/ask', json={"question": "Aaj ka sale kiti?"})
    assert res.status_code == 404

    res_ui = disabled_client.get('/brain/ask')
    assert res_ui.status_code == 404

def test_unauthenticated_access(enabled_client):
    res = enabled_client.post('/api/v1/brain/sql/ask', json={"question": "Aaj ka sale?"})
    assert res.status_code == 401

def test_role_enforcement_helper_forbidden(enabled_client):
    # 1. Register owner first to have a valid store
    res_reg = enabled_client.post('/api/v1/auth/register_owner', json={
        "store_name": "Ganesh Store",
        "name": "Owner Ramesh",
        "phone": "9998887771",
        "password": "password123"
    })
    assert res_reg.status_code == 201

    # 2. Create helper user for that store
    with enabled_client.application.app_context():
        owner = User.query.filter_by(phone="9998887771").first()
        helper = User(store_id=owner.store_id, name="Helper Shyam", phone="9998887779", role="helper")
        helper.set_password("helperpass123")
        db.session.add(helper)
        db.session.commit()

    # 3. Log out owner and log in as helper
    enabled_client.post('/api/v1/auth/logout')
    res_login = enabled_client.post('/api/v1/auth/login', json={
        "phone": "9998887779",
        "password": "helperpass123"
    })
    assert res_login.status_code == 200

    # 4. Helper attempting to ask SQL should be forbidden
    res = enabled_client.post('/api/v1/brain/sql/ask', json={"question": "Aaj ka sale?"})
    assert res.status_code == 403
    assert res.get_json()["error"]["code"] == "FORBIDDEN_ROLE"

def test_owner_empty_question(enabled_client):
    enabled_client.post('/api/v1/auth/register_owner', json={
        "store_name": "Ganesh Store",
        "name": "Owner Ramesh",
        "phone": "9998887772",
        "password": "password123"
    })

    res = enabled_client.post('/api/v1/brain/sql/ask', json={"question": ""})
    assert res.status_code == 400
    assert res.get_json()["error_code"] == "EMPTY_QUESTION"

@patch('app.brain.generator.BrainSQLGenerator.generate_sql')
def test_successful_ask_flow(mock_gen, enabled_client):
    # Register owner
    enabled_client.post('/api/v1/auth/register_owner', json={
        "store_name": "Ganesh Store",
        "name": "Owner Ramesh",
        "phone": "9998887773",
        "password": "password123"
    })

    # Seed product & transaction
    with enabled_client.application.app_context():
        user = User.query.filter_by(phone="9998887773").first()
        store_id = user.store_id
        p = Product(store_id=store_id, name="Sugar 1kg", unit="kg", price=42.0)
        db.session.add(p)
        db.session.commit()

    mock_gen.return_value = {
        "success": True,
        "sql": "SELECT product_name, selling_price FROM v_products WHERE product_name = 'Sugar 1kg'",
        "referenced_views": {"v_products"},
        "error": None,
        "llm_calls_made": 1
    }

    res = enabled_client.post('/api/v1/brain/sql/ask', json={"question": "Sugar chi kimmat kiti aahe?"})
    assert res.status_code == 200
    data = res.get_json()
    assert data["status"] == "success"
    assert data["row_count"] == 1
    assert data["rows"][0]["product_name"] == "Sugar 1kg"
    assert "₹42.00" in data["summary"] or "42" in data["summary"]

    # Check history endpoint
    res_hist = enabled_client.get('/api/v1/brain/sql/history')
    assert res_hist.status_code == 200
    hist_data = res_hist.get_json()
    assert len(hist_data["history"]) >= 1
    assert hist_data["history"][0]["question"] == "Sugar chi kimmat kiti aahe?"

    # Check UI page rendering
    res_ui = enabled_client.get('/brain/ask')
    assert res_ui.status_code == 200
    assert b"Vyapar Saarthi Brain" in res_ui.data
    assert b"search-input" in res_ui.data
