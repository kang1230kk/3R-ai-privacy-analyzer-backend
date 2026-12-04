"""HTTP API for the ai_privacy_analyzer package."""

from __future__ import annotations

import json
from typing import Any

from fastapi import Depends, FastAPI, File, HTTPException, Query, UploadFile

from ai_privacy_analyzer import (
    CleaningConfig,
    __version__,
    clean_private_csv,
    get_parameter_schema,
    get_step_catalog,
)

app = FastAPI(title="ai_privacy_analyzer API", version=__version__)


@app.get("/health")
def health() -> dict[str, str]:
    """Report that the API is up."""
    return {"status": "ok"}


@app.get("/schema")
def schema() -> dict[str, list[dict[str, Any]]]:
    """Return dynamic parameter and step catalog definitions for the frontend UI."""
    return {
        "parameters": get_parameter_schema(),
        "step_catalog": get_step_catalog(),
    }


def _parse_pipeline(raw_pipeline: str | None) -> list[dict[str, Any]] | None:
    """Parse optional JSON pipeline list from query parameter."""
    if raw_pipeline is None:
        return None
    try:
        parsed = json.loads(raw_pipeline)
    except json.JSONDecodeError as error:
        raise ValueError(f"Invalid pipeline JSON: {error}") from error
    if not isinstance(parsed, list):
        raise ValueError("pipeline must be a JSON array of step objects.")
    return parsed


@app.post("/predict")
def predict(
    file: UploadFile = File(...),
    config: CleaningConfig = Depends(),
    pipeline: str | None = Query(default=None),
) -> dict:
    """Validate and clean an uploaded CSV, returning only safe summaries."""
    try:
        parsed_pipeline = _parse_pipeline(pipeline)
        return clean_private_csv(file.file, config=config, pipeline=parsed_pipeline)
    except ValueError as error:
        raise HTTPException(
            status_code=422, detail=f"{file.filename}: {error}"
        ) from error
