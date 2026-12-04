"""HTTP API for the ai_privacy_analyzer package."""

from __future__ import annotations

from typing import Any

from fastapi import Depends, FastAPI, File, HTTPException, UploadFile

from ai_privacy_analyzer import (
    CleaningConfig,
    __version__,
    clean_private_csv,
    get_parameter_schema,
)

app = FastAPI(title="ai_privacy_analyzer API", version=__version__)


@app.get("/health")
def health() -> dict[str, str]:
    """Report that the API is up."""
    return {"status": "ok"}


@app.get("/schema")
def schema() -> dict[str, list[dict[str, Any]]]:
    """Return dynamic parameter definitions for the frontend UI."""
    return {"parameters": get_parameter_schema()}


@app.post("/predict")
def predict(
    file: UploadFile = File(...),
    config: CleaningConfig = Depends(),
) -> dict:
    """Validate and clean an uploaded CSV, returning only safe summaries."""
    try:
        return clean_private_csv(file.file, config=config)
    except ValueError as error:
        raise HTTPException(
            status_code=422, detail=f"{file.filename}: {error}"
        ) from error
