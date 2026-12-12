import tomllib
from pathlib import Path
import yaml


def test_ci_workflow_and_pyproject_valid():
    root = Path(__file__).resolve().parents[2]
    ci_path = root / ".github" / "workflows" / "ci.yml"
    pyproject_path = root / "pyproject.toml"

    assert ci_path.exists()
    assert pyproject_path.exists()

    ci_text = ci_path.read_text(encoding="utf-8")
    ci_data = yaml.safe_load(ci_text)
    assert "jobs" in ci_data
    assert "python-ci" in ci_data["jobs"]
    assert "node-ci" in ci_data["jobs"]

    for expected_cmd in ("ruff check", "pytest -q", "eval_brain_sql.py", "eval_voice_golden.py", "node --test"):
        assert expected_cmd in ci_text, f"CI missing expected command: {expected_cmd}"

    py_data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    assert "tool" in py_data and "ruff" in py_data["tool"]

