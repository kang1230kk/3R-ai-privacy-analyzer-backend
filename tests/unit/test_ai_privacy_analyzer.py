"""Unit tests for the core privacy-preserving CSV analyzer."""

import io

import pytest

from ai_privacy_analyzer import analyze_private_csv


def test_metadata_and_null_preservation(tmp_path):
    """Missing values remain distinct from zero and raw rows are never exposed."""
    csv_path = tmp_path / "nulls.csv"
    csv_path.write_text(
        "group,value\n" "A,10\n" "A,\n" "B,20\n" "B,30\n" "B,40\n",
        encoding="utf-8",
    )

    result = analyze_private_csv(csv_path)

    assert result["privacy_policy"]["raw_data_isolated"] is True
    assert result["privacy_policy"]["fitted_values_excluded"] is True
    assert result["privacy_policy"]["residuals_excluded"] is True

    meta = result["metadata"]
    assert meta["n_rows"] == 5
    assert meta["n_cols"] == 2
    assert meta["raw_rows_exposed"] == 0
    assert meta["columns"] == [
        {"name": "group", "role": "categorical", "missing_count": 0, "n_unique": 2},
        {"name": "value", "role": "numeric", "missing_count": 1, "n_unique": 4},
    ]

    num = result["numeric_summary"]["value"]
    assert num["count"] == 4
    assert num["missing_count"] == 1
    assert num["mean"] == pytest.approx(25.0, rel=1e-9, abs=1e-9)
    assert num["median"] == pytest.approx(25.0, rel=1e-9, abs=1e-9)

    groups = result["group_summary"]["groups"]
    assert groups[0]["group"] == "A"
    assert groups[0]["count"] == 2
    assert groups[0]["non_null_target_count"] == 1
    assert groups[0]["mean"] == pytest.approx(10.0, rel=1e-9, abs=1e-9)
    assert groups[0]["std"] is None


def test_linear_regression_and_privacy_exclusions(tmp_path):
    """OLS recovers exact coefficients and omits fitted values and residuals."""
    csv_path = tmp_path / "linear.csv"
    csv_path.write_text(
        "x1,x2,y\n"
        "1,0,5.0\n"
        "2,2,7.0\n"
        "3,1,10.5\n"
        "4,4,12.0\n"
        "5,2,16.0\n"
        "6,6,17.0\n",
        encoding="utf-8",
    )

    result = analyze_private_csv(csv_path)
    reg = result["linear_regression"]

    assert reg is not None
    assert reg["target"] == "y"
    assert reg["features"] == ["x1", "x2"]
    assert reg["n_obs"] == 6
    assert reg["intercept"] == pytest.approx(2.0, rel=1e-9, abs=1e-9)
    assert reg["coefficients"]["x1"] == pytest.approx(3.0, rel=1e-9, abs=1e-9)
    assert reg["coefficients"]["x2"] == pytest.approx(-0.5, rel=1e-9, abs=1e-9)
    assert reg["r_squared"] == pytest.approx(1.0, rel=1e-9, abs=1e-9)
    assert reg["rmse"] == pytest.approx(0.0, rel=1e-9, abs=1e-9)
    assert "residuals" not in reg
    assert "fitted_values" not in reg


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
    stream = io.BytesIO(raw_csv)
    result = analyze_private_csv(stream, target="price", group_by="city")

    assert result["metadata"]["n_rows"] == 5
    assert result["group_summary"]["group_column"] == "city"
    assert [g["group"] for g in result["group_summary"]["groups"]] == [
        "Hsinchu",
        "Tainan",
        "Taipei",
    ]
    assert result["linear_regression"]["features"] == ["area_sqm"]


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
            {"group_by": "unknown_group"},
            "not found",
        ),
        (
            "cat,val\na,1\nb,inf\nc,3\nd,4\ne,5\n",
            {},
            "infinite",
        ),
        (
            "cat,val\na,1\nb,-inf\nc,3\nd,4\ne,5\n",
            {},
            "infinite",
        ),
    ],
)
def test_invalid_inputs_raise_value_error(tmp_path, content, kwargs, match_text):
    """Invalid CSV structures or unknown column arguments raise ValueError."""
    bad_path = tmp_path / "bad.csv"
    bad_path.write_text(content, encoding="utf-8")

    with pytest.raises(ValueError, match=match_text):
        analyze_private_csv(bad_path, **kwargs)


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

    result = analyze_private_csv(csv_path)

    missing_summary = result["numeric_summary"]["all_missing"]
    assert missing_summary["count"] == 0
    assert missing_summary["missing_count"] == 5
    assert missing_summary["mean"] is None
    assert missing_summary["std"] is None
    assert missing_summary["median"] is None
    assert result["linear_regression"] is None
