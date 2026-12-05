"""Unit tests for validation, the step runner, and the result summary."""

import io

import pandas as pd
import pytest

import ai_privacy_analyzer.ai_privacy_analyzer as core
from ai_privacy_analyzer import clean_private_csv, get_step_catalog, run_clean_pipeline

HEADER = "department,region,age,bmi,stay_days,billing_amount\n"

SMALL_CSV = HEADER + (
    "Cardiology,North,50,22.5,3,1000.0\n"
    " Cardiology ,North,50,22.5,3,1000.0\n"
    "Cardiology,South,60,,4,3000.0\n"
    "Oncology,,,,,\n"
    "Oncology,East,-3,25.0,2,500.0\n"
    "Oncology,East,40,25.0,2,-10.0\n"
    "Neurology,West,70,30.0,5,\n"
)


def _write(tmp_path, text, name="input.csv"):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_clean_private_csv_counts_rows_per_step(tmp_path):
    """Each step reports rows before, removed, and after."""
    result = clean_private_csv(_write(tmp_path, SMALL_CSV))

    steps = result["flowchart_steps"]
    assert [s["rows_after"] for s in steps] == [7, 7, 6, 5, 3]
    assert [s["rows_removed"] for s in steps] == [0, 0, 1, 1, 2]
    assert steps[0]["title"] == "原始資料輸入"
    assert "def step_1" in steps[1]["code"]
    assert result["metadata"]["n_rows_before"] == 7
    assert result["metadata"]["n_rows_after"] == 3
    assert result["metadata"]["total_rows_removed"] == 4
    assert result["metadata"]["raw_rows_exposed"] == 0
    assert result["privacy_policy"]["raw_rows_exposed"] == 0


def test_missing_values_stay_missing(tmp_path):
    """A kept row with a missing value is counted as missing, never as 0."""
    result = clean_private_csv(_write(tmp_path, SMALL_CSV))

    bmi = result["after_summary"]["bmi"]
    assert bmi["count"] == 2
    assert bmi["missing_count"] == 1
    assert bmi["mean"] == pytest.approx(26.25, rel=1e-9, abs=1e-9)

    neurology = result["group_summary"]["rows"][1]
    assert neurology["department"] == "Neurology"
    assert neurology["count"] == 0
    assert neurology["missing_count"] == 1
    assert neurology["total"] is None
    assert neurology["mean"] is None


def test_group_summary_per_department(tmp_path):
    """The result table sums billing per department, sorted by name."""
    summary = clean_private_csv(_write(tmp_path, SMALL_CSV))["group_summary"]

    assert summary["group_column"] == "department"
    assert summary["value_column"] == "billing_amount"
    cardiology = summary["rows"][0]
    assert cardiology["department"] == "Cardiology"
    assert cardiology["n_rows"] == 2
    assert cardiology["count"] == 2
    assert cardiology["missing_count"] == 0
    assert cardiology["min"] == 1000.0
    assert cardiology["max"] == 3000.0
    assert cardiology["total"] == pytest.approx(4000.0, rel=1e-9, abs=1e-9)
    assert cardiology["mean"] == pytest.approx(2000.0, rel=1e-9, abs=1e-9)
    assert cardiology["median"] == pytest.approx(2000.0, rel=1e-9, abs=1e-9)
    assert [row["department"] for row in summary["rows"]] == [
        "Cardiology",
        "Neurology",
    ]


def test_accepts_file_objects_and_any_column_order():
    """A file object works like a path, and column order does not matter."""
    frame = pd.read_csv(io.StringIO(SMALL_CSV))
    reordered = frame[list(reversed(frame.columns))].to_csv(index=False)

    original_order = clean_private_csv(io.BytesIO(SMALL_CSV.encode("utf-8")))
    from_reordered = clean_private_csv(io.BytesIO(reordered.encode("utf-8")))
    assert from_reordered["group_summary"] == original_order["group_summary"]


def test_run_clean_pipeline_returns_cleaned_frame(tmp_path):
    """run_clean_pipeline also returns the cleaned DataFrame."""
    cleaned, summary = run_clean_pipeline(_write(tmp_path, SMALL_CSV))
    assert cleaned.shape == (3, 6)
    assert summary["metadata"]["n_rows_after"] == 3


@pytest.mark.parametrize(
    ("content", "match_text"),
    [
        ("", "empty or missing a header"),
        (HEADER, "no data rows"),
        (
            "department,region,age,bmi,stay_days\nA,N,1,2,3\n",
            "Missing required column\\(s\\): billing_amount",
        ),
        (
            HEADER.strip() + ",note\nA,N,1,2,3,4,x\n",
            "Unexpected column\\(s\\): note",
        ),
        (HEADER + "A,N,30,22,3,10\nA,N,abc,22,3,10\n", "'abc' in data row 2"),
        (HEADER + "A,N,30,22,3,inf\n", "billing_amount' contains infinite"),
        (HEADER + "A,N,true,22,3,10\n", "'age' must be numeric, not true/false"),
    ],
)
def test_invalid_inputs_raise_value_error(tmp_path, content, match_text):
    """Invalid CSV content raises ValueError with a clear message."""
    with pytest.raises(ValueError, match=match_text):
        clean_private_csv(_write(tmp_path, content))


def test_failing_step_is_reported_as_value_error(tmp_path, monkeypatch):
    """An exception inside a step becomes a ValueError naming the step."""

    def broken_step(df):
        return df["no_such_column"]

    monkeypatch.setattr(core, "STEPS", (("壞步驟", "測試", broken_step),))
    with pytest.raises(
        ValueError, match="Cleaning step 1 \\(壞步驟\\) failed: KeyError"
    ):
        clean_private_csv(_write(tmp_path, SMALL_CSV))


def test_step_must_return_a_dataframe(tmp_path, monkeypatch):
    """A step that returns something other than a DataFrame is rejected."""
    monkeypatch.setattr(core, "STEPS", (("回傳數字", "測試", lambda df: 1),))
    with pytest.raises(ValueError, match="must return a DataFrame, not int"):
        clean_private_csv(_write(tmp_path, SMALL_CSV))


def test_step_catalog_for_exploration():
    """The exploration studio still gets its allowlisted step catalog."""
    assert [op["op"] for op in get_step_catalog()] == [
        "trim_whitespace",
        "drop_duplicates",
        "drop_missing_rows",
        "drop_negative",
        "filter_outliers_iqr",
        "filter_range",
    ]
