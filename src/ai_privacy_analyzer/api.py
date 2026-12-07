"""HTTP API for the ai_privacy_analyzer package."""

from __future__ import annotations

import json
from pathlib import PurePath
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Response, UploadFile

from ai_privacy_analyzer import (
    __version__,
    clean_private_csv,
    execute_data_command,
    get_dataset_contract,
    get_pipeline_steps,
    get_step_catalog,
    run_clean_pipeline,
)
from ai_privacy_analyzer.render import export_pipeline

app = FastAPI(title="ai_privacy_analyzer API", version=__version__)


# GET /health：回傳 {"status": "ok"}，讓別人確認服務還活著。
@app.get("/health")
def health() -> dict[str, str]:
    """Report that the API is up."""
    return {"status": "ok"}


# GET /schema：回傳需要的欄位、清理步驟和工作室可用的操作清單。
@app.get("/schema")
def schema() -> dict[str, Any]:
    """Return the dataset contract, the cleaning steps, and the step catalog."""
    return {
        # Kept empty so frontends up to v5.3.2 still read this response; the
        # cleaning parameters were replaced by the steps in pipeline_steps.py.
        "parameters": [],
        "dataset": get_dataset_contract(),
        "pipeline_steps": get_pipeline_steps(),
        "step_catalog": get_step_catalog(),
    }


# 把表單送來的 pipeline JSON 字串轉成 list，格式錯誤就丟出 ValueError。
def _parse_pipeline(raw_pipeline: str | None) -> list[dict[str, Any]] | None:
    """Parse an optional JSON pipeline list sent by the exploration studio."""
    if raw_pipeline is None:
        return None
    try:
        parsed = json.loads(raw_pipeline)
    except json.JSONDecodeError as error:
        raise ValueError(f"Invalid pipeline JSON: {error}") from error
    if not isinstance(parsed, list):
        raise ValueError("pipeline must be a JSON array of step objects.")
    return parsed


# POST /predict：清理上傳的 CSV 並回傳摘要；輸入不合法回 HTTP 422。
@app.post("/predict")
def predict(file: UploadFile = File(...)) -> dict:
    """Clean an uploaded hospital billing CSV and return the summary as JSON."""
    try:
        return clean_private_csv(file.file)
    except ValueError as error:
        raise HTTPException(
            status_code=422, detail=f"{file.filename}: {error}"
        ) from error


# 依上傳檔名產生下載檔名，例如 bills.csv -> bills_cleaned.csv。
def _cleaned_file_name(upload_name: str | None) -> str:
    """Name the download after the upload, e.g. bills.csv -> bills_cleaned.csv."""
    stem = PurePath(upload_name or "data.csv").stem or "data"
    safe = "".join(
        ch if ch.isascii() and (ch.isalnum() or ch in "-_") else "_" for ch in stem
    )
    return f"{safe}_cleaned.csv"


# POST /clean-csv：用同一套步驟清理，回傳清理後的資料列 CSV 給上傳者下載。
@app.post("/clean-csv")
def clean_csv(file: UploadFile = File(...)) -> Response:
    """Clean an uploaded CSV with the same steps as /predict and return the rows.

    Unlike /predict, the response contains the cleaned data rows. It is meant
    only for the person who uploaded the file; the AI assistant never calls it.
    """
    try:
        cleaned, _ = run_clean_pipeline(file.file)
    except ValueError as error:
        raise HTTPException(
            status_code=422, detail=f"{file.filename}: {error}"
        ) from error
    return Response(
        # convert_dtypes() writes whole-number columns with missing values as
        # 23, not 23.0; missing values stay empty cells.
        content=cleaned.convert_dtypes().to_csv(index=False, lineterminator="\n"),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": (
                f'attachment; filename="{_cleaned_file_name(file.filename)}"'
            )
        },
    )


# POST /execute：工作室試跑清理步驟和資料指令（不屬於正式清理流程）。
@app.post("/execute")
def execute(
    file: UploadFile = File(...),
    pipeline: str | None = Form(default=None),
    code: str | None = Form(default=None),
    max_rows: int = Form(default=200),
) -> dict:
    """Try out pipeline steps and data commands in the exploration studio."""
    try:
        parsed_pipeline = _parse_pipeline(pipeline)
        return execute_data_command(
            file.file,
            pipeline=parsed_pipeline,
            code=code,
            max_rows=max_rows,
        )
    except ValueError as error:
        raise HTTPException(
            status_code=422, detail=f"{file.filename}: {error}"
        ) from error


# POST /export：把工作室定稿的流程轉成套件程式碼檔案，準備開 PR。
@app.post("/export")
def export(
    file: UploadFile = File(...),
    pipeline: str = Form(...),
    group_column: str = Form(...),
    value_column: str = Form(...),
) -> dict:
    """Turn a final studio pipeline into package files for a pull request."""
    try:
        parsed_pipeline = _parse_pipeline(pipeline) or []
        return export_pipeline(file.file, parsed_pipeline, group_column, value_column)
    except ValueError as error:
        raise HTTPException(
            status_code=422, detail=f"{file.filename}: {error}"
        ) from error
