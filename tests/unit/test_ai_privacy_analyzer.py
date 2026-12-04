"""Unit tests for the core deterministic blind CSV cleaning module."""

import io

import pytest

from ai_privacy_analyzer import (
    clean_private_csv,
    get_parameter_schema,
    get_step_catalog,
)


def test_parameter_schema_structure():
    """get_parameter_schema exposes dynamic UI controls and defaults."""
    schema = get_parameter_schema()
    names = [item["name"] for item in schema]
    assert names == [
        "drop_duplicates",
        "max_missing_ratio",
        "iqr_multiplier",
        "min_value",
        "max_value",
        "target",
    ]
    by_name = {item["name"]: item for item in schema}
    assert by_name["drop_duplicates"]["type"] == "bool"
    assert by_name["max_missing_ratio"]["type"] == "slider"
    assert by_name["iqr_multiplier"]["default"] == 1.5


def test_cleaning_steps_and_null_preservation(tmp_path):
    """Pipeline cleans duplicates, missing rows, and outliers while keeping NaN."""
    csv_path = tmp_path / "dirty.csv"
    csv_path.write_text(
        "group,score,value\n"
        "A,80,10\n"
        "A,80,10\n"
        "A,85,12\n"
        "B,75,14\n"
        "B,78,16\n"
        "B,,18\n"
        "A,,\n"
        "B,90,500\n",
        encoding="utf-8",
    )

    result = clean_private_csv(
        csv_path,
        drop_duplicates=True,
        max_missing_ratio=0.5,
        iqr_multiplier=1.5,
    )

    assert result["privacy_policy"] == {
        "raw_data_isolated": True,
        "ai_blind_mode": True,
        "raw_rows_exposed": 0,
    }
    assert result["metadata"]["n_rows_before"] == 8
    assert result["metadata"]["n_rows_after"] == 5
    assert result["metadata"]["total_rows_removed"] == 3
    assert result["metadata"]["raw_rows_exposed"] == 0

    steps = result["flowchart_steps"]
    assert [s["rows_after"] for s in steps] == [8, 7, 6, 5]
    assert [s["rows_removed"] for s in steps] == [0, 1, 1, 1]

    # Step 4 output must preserve the remaining NaN in 'score' (not replace with 0)
    assert steps[3]["missing_cells_after"] == 1
    score_after = result["after_summary"]["score"]
    assert score_after["count"] == 4
    assert score_after["missing_count"] == 1
    assert score_after["mean"] == pytest.approx(
        (80 + 85 + 75 + 78) / 4, rel=1e-9, abs=1e-9
    )

    val_after = result["after_summary"]["value"]
    assert val_after["count"] == 5
    assert val_after["mean"] == pytest.approx(
        (10 + 12 + 14 + 16 + 18) / 5, rel=1e-9, abs=1e-9
    )


def test_min_max_bounds_and_null_target_kept(tmp_path):
    """Explicit min_value and max_value filter targets while keeping target nulls."""
    csv_path = tmp_path / "bounds.csv"
    csv_path.write_text(
        "cat,val\n" "A,5\n" "A,10\n" "A,20\n" "B,30\n" "B,100\n" "B,\n",
        encoding="utf-8",
    )

    result = clean_private_csv(
        csv_path,
        drop_duplicates=False,
        max_missing_ratio=1.0,
        iqr_multiplier=10.0,
        min_value=10.0,
        max_value=50.0,
    )

    assert result["metadata"]["n_rows_after"] == 4
    assert result["after_summary"]["val"]["count"] == 3
    assert result["after_summary"]["val"]["missing_count"] == 1
    assert result["after_summary"]["val"]["mean"] == pytest.approx(
        20.0, rel=1e-9, abs=1e-9
    )


def test_generic_csv_arbitrary_schema_and_bytes_stream():
    """Arbitrary CSV schemas and seekable byte streams work out of the box."""
    raw_csv = (
        b"city,area_sqm,price\n"
        b"Taipei,30,1500\n"
        b"Taipei,40,2000\n"
        b"Tainan,50,1250\n"
        b"Tainan,60,1500\n"
        b"Hsinchu,35,1400\n"
    )
    result = clean_private_csv(io.BytesIO(raw_csv), target="price")

    assert result["metadata"]["n_rows_before"] == 5
    assert result["parameters"]["target"] == "price"
    assert len(result["flowchart_steps"]) == 4


def test_all_missing_numeric_column_preserves_none(tmp_path):
    """All-missing numeric columns report None rather than zero and do not crash."""
    csv_path = tmp_path / "all_nan.csv"
    csv_path.write_text(
        "group,valid_num,all_missing\n"
        "A,10,\n"
        "A,20,\n"
        "B,30,\n"
        "B,40,\n"
        "B,50,\n",
        encoding="utf-8",
    )

    result = clean_private_csv(csv_path, max_missing_ratio=1.0)

    missing_summary = result["after_summary"]["all_missing"]
    assert missing_summary["count"] == 0
    assert missing_summary["missing_count"] == 5
    assert missing_summary["mean"] is None
    assert missing_summary["std"] is None
    assert missing_summary["median"] is None


@pytest.mark.parametrize(
    "content, kwargs, match_text",
    [
        ("", {}, "empty"),
        ("only_one_col\n1\n2\n3\n4\n5\n", {}, "at least 2 columns"),
        ("a,b\n1,2\n3,4\n", {}, "at least 5 data rows"),
        (
            "name,city\nA,Taipei\nB,Tainan\nC,Taichung\nD,Taipei\nE,Hsinchu\n",
            {},
            "at least one numeric column",
        ),
        ("cat,val\na,1\nb,inf\nc,3\nd,4\ne,5\n", {}, "infinite"),
        ("cat,val\na,1\nb,-inf\nc,3\nd,4\ne,5\n", {}, "infinite"),
        (
            "cat,val\na,1\nb,2\nc,3\nd,4\ne,5\n",
            {"target": "missing_col"},
            "not found",
        ),
        (
            "cat,val\na,1\nb,2\nc,3\nd,4\ne,5\n",
            {"target": "cat"},
            "must be numeric",
        ),
        (
            "cat,val\na,1\nb,2\nc,3\nd,4\ne,5\n",
            {"max_missing_ratio": 1.5},
            "max_missing_ratio",
        ),
        (
            "cat,val\na,1\nb,2\nc,3\nd,4\ne,5\n",
            {"iqr_multiplier": 0.0},
            "iqr_multiplier",
        ),
        (
            "cat,val\na,1\nb,2\nc,3\nd,4\ne,5\n",
            {"min_value": 100.0, "max_value": 10.0},
            "min_value cannot be greater than max_value",
        ),
    ],
)
def test_invalid_inputs_raise_value_error(tmp_path, content, kwargs, match_text):
    """Invalid CSV structures or cleaning parameters raise ValueError."""
    bad_path = tmp_path / "bad.csv"
    bad_path.write_text(content, encoding="utf-8")

    with pytest.raises(ValueError, match=match_text):
        clean_private_csv(bad_path, **kwargs)


def test_composable_pipeline_and_empty_start(tmp_path):
    """Composable pipeline supports empty start and ordered allowlisted ops."""
    catalog = get_step_catalog()
    assert [item["op"] for item in catalog] == [
        "trim_whitespace",
        "drop_duplicates",
        "drop_missing_rows",
        "drop_negative",
        "filter_outliers_iqr",
        "filter_range",
    ]

    csv_path = tmp_path / "composable.csv"
    csv_path.write_text(
        "dept,val\n"
        "  Cardio ,10\n"
        "Cardio,10\n"
        "Neuro,20\n"
        "Neuro,-5\n"
        "Onco,30\n"
        "Onco,500\n"
        "Peds,\n",
        encoding="utf-8",
    )

    empty_res = clean_private_csv(csv_path, pipeline=[])
    assert len(empty_res["flowchart_steps"]) == 1
    assert empty_res["metadata"]["n_rows_before"] == 7
    assert empty_res["metadata"]["n_rows_after"] == 7

    full_res = clean_private_csv(
        csv_path,
        pipeline=[
            {"op": "trim_whitespace"},
            {"op": "drop_duplicates"},
            {"op": "drop_negative", "target": "val"},
            {"op": "filter_outliers_iqr", "iqr_multiplier": 1.5, "target": "val"},
            {"op": "filter_range", "min_value": 10, "max_value": 25, "target": "val"},
        ],
    )
    assert [s["rows_after"] for s in full_res["flowchart_steps"]] == [7, 7, 6, 5, 4, 3]

    with pytest.raises(ValueError, match="Unsupported pipeline operation"):
        clean_private_csv(csv_path, pipeline=[{"op": "exec_code"}])
