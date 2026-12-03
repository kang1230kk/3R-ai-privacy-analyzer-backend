"""HTTP API for the ai_privacy_analyzer package."""

from __future__ import annotations

from fastapi import FastAPI, File, HTTPException, Query, UploadFile

from ai_privacy_analyzer import __version__, analyze_private_csv

app = FastAPI(title="ai_privacy_analyzer API", version=__version__)


@app.get("/health")
def health() -> dict[str, str]:
    """Report that the API is up."""
    return {"status": "ok"}


@app.post("/predict")
def predict(
    file: UploadFile = File(...),
    target: str | None = Query(default=None),
    group_by: str | None = Query(default=None),
) -> dict:
    """Validate an uploaded CSV and return privacy-safe aggregate results."""
    try:
        return analyze_private_csv(file.file, target=target, group_by=group_by)
    except ValueError as error:
        raise HTTPException(
            status_code=422, detail=f"{file.filename}: {error}"
        ) from error
