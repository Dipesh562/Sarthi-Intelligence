from pathlib import Path
from app import create_app


def test_api_contract_v1_covers_all_live_routes():
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    contract_path = Path(__file__).resolve().parents[2] / "docs" / "sarthi-plan" / "api_contract_v1.md"
    assert contract_path.exists()
    contract_text = contract_path.read_text(encoding="utf-8")

    missing = []
    for rule in app.url_map.iter_rules():
        if rule.endpoint == "static":
            continue
        if rule.rule not in contract_text:
            missing.append(f"{rule.endpoint} ({rule.rule})")

    assert not missing, f"Routes missing from api_contract_v1.md: {missing}"

