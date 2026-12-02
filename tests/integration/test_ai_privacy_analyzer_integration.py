"""Integration tests for the ai_privacy_analyzer CLI and sample CSV."""

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from ai_privacy_analyzer.scripts.ai_privacy_analyzer_script import (
    ai_privacy_analyzer_cli,
)

SAMPLE_CSV = Path(__file__).resolve().parents[1] / "data" / "insurance_sample.csv"


def test_cli_on_insurance_sample_csv():
    """CLI analyzes the committed insurance sample without exposing raw rows."""
    runner = CliRunner()
    result = runner.invoke(ai_privacy_analyzer_cli, ["--input", str(SAMPLE_CSV)])

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)

    assert payload["privacy_policy"]["raw_data_isolated"] is True
    assert payload["metadata"]["n_rows"] == 25
    assert payload["metadata"]["n_cols"] == 7
    assert payload["metadata"]["raw_rows_exposed"] == 0
    assert payload["numeric_summary"]["age"]["count"] == 25
    assert payload["numeric_summary"]["charges"]["mean"] == pytest.approx(
        12458.7944872, rel=1e-9, abs=1e-9
    )
    assert payload["linear_regression"]["target"] == "charges"
    assert "residuals" not in payload["linear_regression"]
    assert "fitted_values" not in payload["linear_regression"]


def test_cli_rejects_invalid_csv(tmp_path):
    """CLI exits non-zero with a clear message on invalid CSV inputs."""
    bad_csv = tmp_path / "too_small.csv"
    bad_csv.write_text("a,b\n1,2\n", encoding="utf-8")

    runner = CliRunner()
    result = runner.invoke(ai_privacy_analyzer_cli, ["--input", str(bad_csv)])

    assert result.exit_code != 0
    assert "at least 5 data rows" in result.output
