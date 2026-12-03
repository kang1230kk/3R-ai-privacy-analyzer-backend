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


def test_predict_valid_csv_and_optional_params():
    """POST /predict isolates raw rows and forwards optional target and group_by."""
    csv_bytes = (
        b"city,area,price\n"
        b"Taipei,30,1500\n"
        b"Taipei,40,2000\n"
        b"Tainan,50,1250\n"
        b"Tainan,60,1500\n"
        b"Hsinchu,35,1400\n"
    )
    response = client.post(
        "/predict",
        files={"file": ("sample.csv", csv_bytes, "text/csv")},
        params={"target": "price", "group_by": "city"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["metadata"]["n_rows"] == 5
    assert payload["metadata"]["raw_rows_exposed"] == 0
    assert payload["group_summary"]["group_column"] == "city"
    assert payload["linear_regression"]["target"] == "price"
    assert payload["linear_regression"]["coefficients"]["area"] == pytest.approx(
        -245 / 58, rel=1e-9, abs=1e-9
    )
    assert "residuals" not in payload["linear_regression"]
    assert "fitted_values" not in payload["linear_regression"]


@pytest.mark.parametrize(
    "filename, content, expected_detail",
    [
        ("empty.csv", b"", "empty"),
        ("small.csv", b"a,b\n1,2\n3,4\n", "at least 5 data rows"),
    ],
)
def test_predict_invalid_csv_returns_422(filename, content, expected_detail):
    """POST /predict returns HTTP 422 with a clear message for invalid CSVs."""
    response = client.post(
        "/predict",
        files={"file": (filename, content, "text/csv")},
    )

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert filename in detail
    assert expected_detail in detail
