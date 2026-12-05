"""Integration tests: the CLI and the API on the committed sample CSV."""

import json
from pathlib import Path

import pytest
from click.testing import CliRunner
from fastapi.testclient import TestClient

from ai_privacy_analyzer.agreement import find_mismatches
from ai_privacy_analyzer.api import app
from ai_privacy_analyzer.scripts.ai_privacy_analyzer_script import (
    ai_privacy_analyzer_cli,
)

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
SAMPLE_CSV = DATA_DIR / "hospital_sample.csv"
EXPECTED_JSON = DATA_DIR / "hospital_sample_expected.json"


def _run_cli(path):
    result = CliRunner().invoke(ai_privacy_analyzer_cli, ["--input", str(path)])
    assert result.exit_code == 0, result.output
    return json.loads(result.output)


def test_cli_on_sample_csv():
    """The CLI cleans the first 50 rows of the dataset step by step."""
    payload = _run_cli(SAMPLE_CSV)

    steps = payload["flowchart_steps"]
    # 50 rows; 2 duplicates (one only after trimming spaces); 2 rows missing
    # 5 values; 3 negative billing amounts and 1 negative age.
    assert [s["rows_after"] for s in steps] == [50, 50, 48, 46, 42]
    assert [s["rows_removed"] for s in steps] == [0, 0, 2, 2, 4]
    assert payload["after_summary"]["bmi"]["missing_count"] == 4

    pediatrics = payload["group_summary"]["rows"][4]
    assert pediatrics["department"] == "Pediatrics"
    assert pediatrics["n_rows"] == 9
    assert pediatrics["max"] == 310449.42
    assert pediatrics["total"] == pytest.approx(461667.99, rel=1e-9, abs=1e-9)


def test_cli_output_matches_expected_file():
    """The CLI output agrees with the committed expected output.

    Agreement rules are in ai_privacy_analyzer.agreement: everything exact
    except derived decimals (mean, std, median, total) within 1e-9.
    """
    expected = json.loads(EXPECTED_JSON.read_text(encoding="utf-8"))
    assert not find_mismatches(expected, _run_cli(SAMPLE_CSV))


def test_cli_and_api_give_the_same_answer():
    """POST /predict returns exactly what the CLI prints for the same CSV."""
    response = TestClient(app).post(
        "/predict",
        files={"file": ("sample.csv", SAMPLE_CSV.read_bytes(), "text/csv")},
    )
    assert response.status_code == 200
    assert response.json() == _run_cli(SAMPLE_CSV)


def test_cli_rejects_invalid_csv(tmp_path):
    """The CLI exits non-zero with a clear message on invalid input."""
    bad_csv = tmp_path / "bad.csv"
    bad_csv.write_text("department,region\nA,N\n", encoding="utf-8")

    result = CliRunner().invoke(ai_privacy_analyzer_cli, ["--input", str(bad_csv)])
    assert result.exit_code != 0
    assert "Missing required column(s): age, bmi" in result.output
