"""Unit tests for the FastAPI endpoints."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ai_privacy_analyzer.api import app

client = TestClient(app)

SAMPLE_CSV = Path(__file__).resolve().parents[1] / "data" / "hospital_sample.csv"
HEADER = b"department,region,age,bmi,stay_days,billing_amount\n"


def test_health_endpoint():
    """GET /health returns status ok."""
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_schema_endpoint():
    """GET /schema exposes the dataset contract and the exploration catalog."""
    response = client.get("/schema")
    assert response.status_code == 200
    body = response.json()
    assert body["parameters"] == []
    assert body["dataset"]["required_columns"] == [
        "department",
        "region",
        "age",
        "bmi",
        "stay_days",
        "billing_amount",
    ]
    assert body["dataset"]["group_column"] == "department"
    assert [op["op"] for op in body["step_catalog"]] == [
        "trim_whitespace",
        "drop_duplicates",
        "drop_missing_rows",
        "drop_negative",
        "filter_outliers_iqr",
        "filter_range",
    ]


def test_predict_valid_csv():
    """POST /predict cleans the sample CSV and returns the summary."""
    response = client.post(
        "/predict",
        files={"file": ("sample.csv", SAMPLE_CSV.read_bytes(), "text/csv")},
    )

    assert response.status_code == 200
    payload = response.json()
    assert [s["rows_after"] for s in payload["flowchart_steps"]] == [
        50,
        50,
        48,
        46,
        42,
    ]
    assert payload["metadata"]["raw_rows_exposed"] == 0
    assert len(payload["group_summary"]["rows"]) == 5


@pytest.mark.parametrize(
    "filename, content, expected_detail",
    [
        ("empty.csv", b"", "empty"),
        ("header_only.csv", HEADER, "no data rows"),
        (
            "missing.csv",
            b"department,region,age\nA,N,1\n",
            "Missing required column(s): bmi, stay_days, billing_amount",
        ),
        ("text_age.csv", HEADER + b"A,N,old,22,3,10\n", "'old' in data row 1"),
        ("inf.csv", HEADER + b"A,N,30,22,3,-inf\n", "infinite values"),
    ],
)
def test_predict_invalid_input_returns_422(filename, content, expected_detail):
    """POST /predict returns HTTP 422 with a clear message on invalid CSV."""
    response = client.post(
        "/predict",
        files={"file": (filename, content, "text/csv")},
    )

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert filename in detail
    assert expected_detail in detail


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
