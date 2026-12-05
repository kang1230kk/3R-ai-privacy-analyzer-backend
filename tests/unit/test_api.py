"""Unit tests for the FastAPI endpoints."""

import io
import json
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from ai_privacy_analyzer import run_clean_pipeline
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


def test_schema_lists_the_steps_predict_runs():
    """GET /schema shows the cleaning flow, with no data, before any upload."""
    listed = client.get("/schema").json()["pipeline_steps"]
    response = client.post(
        "/predict",
        files={"file": ("sample.csv", SAMPLE_CSV.read_bytes(), "text/csv")},
    )
    ran = response.json()["flowchart_steps"][1:]

    assert [set(step) for step in listed] == [{"title", "description", "code"}] * 4
    assert [(step["title"], step["description"], step["code"]) for step in listed] == [
        (step["title"], step["description"], step["code"]) for step in ran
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


def test_clean_csv_returns_the_rows_predict_counts():
    """POST /clean-csv returns the cleaned rows that /predict summarises."""
    content = SAMPLE_CSV.read_bytes()
    response = client.post(
        "/clean-csv", files={"file": ("my bills.csv", content, "text/csv")}
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert response.headers["content-disposition"] == (
        'attachment; filename="my_bills_cleaned.csv"'
    )
    downloaded = pd.read_csv(io.BytesIO(response.content))
    expected, summary = run_clean_pipeline(io.BytesIO(content))
    assert len(downloaded) == summary["metadata"]["n_rows_after"] == 42
    assert list(downloaded.columns) == list(expected.columns)
    pd.testing.assert_frame_equal(
        downloaded, expected.reset_index(drop=True), check_dtype=False
    )


def test_clean_csv_invalid_input_returns_422():
    """POST /clean-csv rejects invalid CSV like /predict does."""
    response = client.post(
        "/clean-csv",
        files={"file": ("bad.csv", b"department,region\nA,N\n", "text/csv")},
    )
    assert response.status_code == 422
    assert "bad.csv" in response.json()["detail"]


EXPORT_PIPELINE = (
    '[{"op":"custom_code","title":"t","code":"df = df.drop_duplicates()"},'
    '{"op":"drop_negative","target":"billing_amount"}]'
)


def test_export_returns_generated_files_without_data():
    """POST /export returns the spec and both modules, and no data rows."""
    response = client.post(
        "/export",
        files={"file": ("sample.csv", SAMPLE_CSV.read_bytes(), "text/csv")},
        data={
            "pipeline": EXPORT_PIPELINE,
            "group_column": "department",
            "value_column": "billing_amount",
        },
    )

    assert response.status_code == 200
    files = {item["path"]: item["content"] for item in response.json()["files"]}
    assert list(files) == [
        "clean_data.pipeline.json",
        "src/ai_privacy_analyzer/dataset.py",
        "src/ai_privacy_analyzer/pipeline_steps.py",
    ]
    assert '"group_column": "department"' in files["clean_data.pipeline.json"]
    assert "def step_2" in files["src/ai_privacy_analyzer/pipeline_steps.py"]
    assert "Cardiology" not in "".join(files.values())


def test_export_accepts_a_description_ending_in_a_quote():
    """A step description ending in a quote no longer breaks /export (was 500)."""
    pipeline = [{"op": "drop_duplicates", "description": '請刪除 "x"'}]
    response = client.post(
        "/export",
        files={"file": ("sample.csv", SAMPLE_CSV.read_bytes(), "text/csv")},
        data={
            "pipeline": json.dumps(pipeline, ensure_ascii=False),
            "group_column": "department",
            "value_column": "billing_amount",
        },
    )
    assert response.status_code == 200


@pytest.mark.parametrize(
    ("pipeline", "group_column", "value_column", "expected_detail"),
    [
        (
            json.dumps(
                [{"op": "custom_code", "title": "壞步驟", "code": "df = df['nope']"}]
            ),
            "department",
            "billing_amount",
            "Step 1 (壞步驟) failed on this CSV: KeyError",
        ),
        (EXPORT_PIPELINE, "nope", "billing_amount", "group_column 'nope'"),
        (EXPORT_PIPELINE, "department", "region", "value_column 'region'"),
        (
            '[{"op":"custom_code","code":"import os"}]',
            "department",
            "age",
            "Disallowed",
        ),
        ("{bad json", "department", "age", "Invalid pipeline JSON"),
    ],
)
def test_export_rejects_invalid_requests(
    pipeline, group_column, value_column, expected_detail
):
    """POST /export returns HTTP 422 with a clear message."""
    response = client.post(
        "/export",
        files={"file": ("sample.csv", SAMPLE_CSV.read_bytes(), "text/csv")},
        data={
            "pipeline": pipeline,
            "group_column": group_column,
            "value_column": value_column,
        },
    )
    assert response.status_code == 422
    assert expected_detail in response.json()["detail"]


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
