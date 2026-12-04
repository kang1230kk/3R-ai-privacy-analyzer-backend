"""Unit tests for the FastAPI endpoints."""

import pytest
from fastapi.testclient import TestClient

from ai_privacy_analyzer.api import app

client = TestClient(app)


def test_health_endpoint():
    """GET /health returns status ok."""
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_schema_endpoint():
    """GET /schema exposes dynamic parameters and composable step catalog."""
    response = client.get("/schema")
    assert response.status_code == 200
    body = response.json()
    parameters = body["parameters"]
    names = [item["name"] for item in parameters]
    assert names == [
        "drop_duplicates",
        "max_missing_ratio",
        "iqr_multiplier",
        "min_value",
        "max_value",
        "target",
    ]
    for item in parameters:
        assert "label" in item and item["label"]
        assert "type" in item and item["type"] in {"bool", "slider", "number", "text"}
        assert "default" in item
        if item["type"] == "slider":
            assert item["min"] < item["max"]
            assert item["step"] > 0

    assert [op["op"] for op in body["step_catalog"]] == [
        "trim_whitespace",
        "drop_duplicates",
        "drop_missing_rows",
        "drop_negative",
        "filter_outliers_iqr",
        "filter_range",
    ]


def test_predict_valid_csv_with_cleaning_params():
    """POST /predict isolates raw rows and applies requested cleaning params."""
    csv_bytes = (
        b"city,area,price\n"
        b"Taipei,30,1500\n"
        b"Taipei,30,1500\n"
        b"Taipei,40,2000\n"
        b"Tainan,50,1250\n"
        b"Tainan,60,1500\n"
        b"Hsinchu,35,1400\n"
    )
    response = client.post(
        "/predict",
        files={"file": ("sample.csv", csv_bytes, "text/csv")},
        params={
            "drop_duplicates": "true",
            "max_missing_ratio": "0.5",
            "iqr_multiplier": "2.0",
            "min_value": "1300",
            "target": "price",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["metadata"]["n_rows_before"] == 6
    assert payload["metadata"]["n_rows_after"] == 3
    assert payload["metadata"]["raw_rows_exposed"] == 0
    assert len(payload["flowchart_steps"]) == 4
    assert "step_summary" in payload["flowchart_steps"][0]


@pytest.mark.parametrize(
    "filename, content, params, expected_detail",
    [
        ("empty.csv", b"", {}, "empty"),
        ("small.csv", b"a,b\n1,2\n3,4\n", {}, "at least 5 data rows"),
        (
            "valid.csv",
            b"a,b\n1,2\n3,4\n5,6\n7,8\n9,10\n",
            {"iqr_multiplier": "-1"},
            "iqr_multiplier",
        ),
        (
            "valid.csv",
            b"a,b\n1,2\n3,4\n5,6\n7,8\n9,10\n",
            {"min_value": "100", "max_value": "10"},
            "min_value cannot be greater than max_value",
        ),
        (
            "valid.csv",
            b"a,b\n1,2\n3,4\n5,6\n7,8\n9,10\n",
            {"max_missing_ratio": "1.5"},
            "max_missing_ratio",
        ),
        (
            "valid.csv",
            b"cat,val\na,1\nb,2\nc,3\nd,4\ne,5\n",
            {"target": "cat"},
            "must be numeric",
        ),
        (
            "valid.csv",
            b"cat,val\na,1\nb,2\nc,3\nd,4\ne,5\n",
            {"pipeline": "{bad json"},
            "Invalid pipeline JSON",
        ),
        (
            "valid.csv",
            b"cat,val\na,1\nb,2\nc,3\nd,4\ne,5\n",
            {"pipeline": '[{"op":"eval_hack"}]'},
            "Unsupported pipeline operation",
        ),
    ],
)
def test_predict_invalid_input_returns_422(filename, content, params, expected_detail):
    """POST /predict returns HTTP 422 with a clear message on invalid CSV or params."""
    response = client.post(
        "/predict",
        files={"file": (filename, content, "text/csv")},
        params=params,
    )

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert filename in detail
    assert expected_detail in detail


def test_predict_empty_and_composable_pipeline():
    """POST /predict executes empty and multi-step composable pipelines."""
    csv_bytes = b"dept,val\n" b" A ,10\n" b"A,10\n" b"B,20\n" b"B,-5\n" b"C,30\n"
    res_empty = client.post(
        "/predict",
        files={"file": ("c.csv", csv_bytes, "text/csv")},
        params={"pipeline": "[]"},
    )
    assert res_empty.status_code == 200
    assert len(res_empty.json()["flowchart_steps"]) == 1

    res_steps = client.post(
        "/predict",
        files={"file": ("c.csv", csv_bytes, "text/csv")},
        params={
            "pipeline": (
                '[{"op":"trim_whitespace"},'
                '{"op":"drop_duplicates"},'
                '{"op":"drop_negative","target":"val"}]'
            )
        },
    )
    assert res_steps.status_code == 200
    assert [s["rows_after"] for s in res_steps.json()["flowchart_steps"]] == [
        5,
        5,
        4,
        3,
    ]


def test_execute_endpoint_runs_commands_and_blocks_unsafe_code():
    """POST /execute returns cleaned preview, table results, and 422 on unsafe AST."""
    csv_bytes = b"dept,val\n A ,10\n A ,10\n B ,20\n B ,-5\n C ,30\n"
    res = client.post(
        "/execute",
        files={"file": ("c.csv", csv_bytes, "text/csv")},
        data={
            "pipeline": (
                '[{"op":"trim_whitespace"},' '{"op":"drop_negative","target":"val"}]'
            ),
            "code": "df[df['val'] >= 20]",
            "max_rows": "50",
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["analysis"]["metadata"]["raw_rows_exposed"] == 0
    assert body["cleaned_preview"]["total_rows"] == 4
    assert body["execution"]["ok"] is True
    assert body["execution"]["result_type"] == "table"
    assert len(body["execution"]["rows"]) == 2

    res_runtime = client.post(
        "/execute",
        files={"file": ("c.csv", csv_bytes, "text/csv")},
        data={"pipeline": "[]", "code": "df['no_such_col']"},
    )
    assert res_runtime.status_code == 200
    assert res_runtime.json()["execution"]["ok"] is False

    res_unsafe = client.post(
        "/execute",
        files={"file": ("c.csv", csv_bytes, "text/csv")},
        data={"pipeline": "[]", "code": "import os"},
    )
    assert res_unsafe.status_code == 422
    assert "Disallowed" in res_unsafe.json()["detail"]
