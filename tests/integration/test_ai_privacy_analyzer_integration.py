"""Integration tests for the ai_privacy_analyzer CLI and sample CSVs."""

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from ai_privacy_analyzer.scripts.ai_privacy_analyzer_script import (
    ai_privacy_analyzer_cli,
)

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
DIRTY_CSV = DATA_DIR / "sample_dirty.csv"
INSURANCE_CSV = DATA_DIR / "insurance_sample.csv"


def test_cli_on_sample_dirty_csv():
    """CLI cleans the dirty synthetic fixture deterministically step by step."""
    runner = CliRunner()
    result = runner.invoke(ai_privacy_analyzer_cli, ["--input", str(DIRTY_CSV)])

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)

    assert payload["privacy_policy"]["raw_data_isolated"] is True
    assert payload["metadata"]["raw_rows_exposed"] == 0
    assert payload["metadata"]["n_rows_before"] == 20
    assert payload["metadata"]["n_rows_after"] == 14
    assert payload["metadata"]["total_rows_removed"] == 6

    steps = payload["flowchart_steps"]
    assert [s["rows_after"] for s in steps] == [20, 18, 16, 14]
    assert [s["rows_removed"] for s in steps] == [0, 2, 2, 2]
    assert payload["before_summary"]["value"]["mean"] == pytest.approx(
        24.72222222222222, rel=1e-9, abs=1e-9
    )
    assert payload["after_summary"]["value"]["mean"] == pytest.approx(
        223 / 14, rel=1e-9, abs=1e-9
    )
    assert payload["after_summary"]["score"]["missing_count"] == 1


def test_cli_on_insurance_sample_csv():
    """CLI cleans the committed insurance sample without exposing raw rows."""
    runner = CliRunner()
    result = runner.invoke(ai_privacy_analyzer_cli, ["--input", str(INSURANCE_CSV)])

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)

    assert payload["metadata"]["n_rows_before"] == 25
    assert payload["metadata"]["n_cols"] == 7
    assert payload["metadata"]["raw_rows_exposed"] == 0
    assert payload["before_summary"]["charges"]["mean"] == pytest.approx(
        12458.7944872, rel=1e-9, abs=1e-9
    )


def test_cli_rejects_invalid_csv_and_bad_params(tmp_path):
    """CLI exits non-zero with a clear message on invalid inputs or parameters."""
    bad_csv = tmp_path / "too_small.csv"
    bad_csv.write_text("a,b\n1,2\n", encoding="utf-8")

    runner = CliRunner()
    bad_res = runner.invoke(ai_privacy_analyzer_cli, ["--input", str(bad_csv)])
    assert bad_res.exit_code != 0
    assert "at least 5 data rows" in bad_res.output

    param_res = runner.invoke(
        ai_privacy_analyzer_cli,
        ["--input", str(DIRTY_CSV), "--iqr-multiplier", "-1"],
    )
    assert param_res.exit_code != 0
    assert "iqr_multiplier" in param_res.output


def test_cli_composable_pipeline_option():
    """CLI supports --pipeline JSON array for composable cleaning steps."""
    runner = CliRunner()
    result = runner.invoke(
        ai_privacy_analyzer_cli,
        [
            "--input",
            str(DIRTY_CSV),
            "--pipeline",
            (
                '[{"op":"drop_duplicates"},'
                '{"op":"drop_missing_rows","max_missing_ratio":0.5}]'
            ),
        ],
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert [s["rows_after"] for s in payload["flowchart_steps"]] == [20, 18, 16]
