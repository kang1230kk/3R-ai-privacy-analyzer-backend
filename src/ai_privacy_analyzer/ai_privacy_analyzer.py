"""Core CSV cleaning module for the hospital billing dataset.

This module knows nothing about HTTP or Streamlit. clean_private_csv() is the
one processing function that the CLI and POST /predict both call: it validates
a CSV against the dataset contract (dataset.py), runs the cleaning steps in
pipeline_steps.py one by one, and returns a JSON-safe summary. Missing values
stay missing (never 0), and no raw rows are returned.

The STEP_CATALOG and STEP_HANDLERS below serve only the exploration studio
(executor.py and POST /execute), where steps are tried out before they are
committed to pipeline_steps.py.
"""

from __future__ import annotations

import inspect
import math
from collections.abc import Callable
from pathlib import Path
from typing import IO, Any

import numpy as np
import pandas as pd
from pandas.api.types import is_bool_dtype, is_numeric_dtype

from ai_privacy_analyzer.dataset import (
    GROUP_COLUMN,
    NUMERIC_COLUMNS,
    REQUIRED_COLUMNS,
    VALUE_COLUMN,
    get_dataset_contract,
)
from ai_privacy_analyzer.pipeline_steps import STEPS

MIN_COLUMNS = 2
MIN_ROWS = 5

PRIVACY_POLICY: dict[str, Any] = {
    "raw_data_isolated": True,
    "ai_blind_mode": True,
    "raw_rows_exposed": 0,
}

STEP_CATALOG: list[dict[str, Any]] = [
    {
        "op": "trim_whitespace",
        "label": "Trim Whitespace",
        "description": "Strip leading/trailing spaces in text columns.",
        "params": [],
    },
    {
        "op": "drop_duplicates",
        "label": "Drop Duplicates",
        "description": "Remove exact duplicate rows.",
        "params": [],
    },
    {
        "op": "drop_missing_rows",
        "label": "Missing-Ratio Filter",
        "description": "Drop rows exceeding max missing column fraction.",
        "params": [
            {
                "name": "max_missing_ratio",
                "label": "Max missing ratio",
                "type": "slider",
                "min": 0.0,
                "max": 1.0,
                "step": 0.05,
                "default": 0.5,
            }
        ],
    },
    {
        "op": "drop_negative",
        "label": "Drop Negative Values",
        "description": "Remove rows where numeric target < 0 (preserves nulls).",
        "params": [
            {
                "name": "target",
                "label": "Target column",
                "type": "text",
                "default": None,
            }
        ],
    },
    {
        "op": "filter_outliers_iqr",
        "label": "IQR Outlier Filter",
        "description": "Keep non-null target values within [Q1 - k*IQR, Q3 + k*IQR].",
        "params": [
            {
                "name": "iqr_multiplier",
                "label": "IQR multiplier",
                "type": "slider",
                "min": 0.5,
                "max": 5.0,
                "step": 0.1,
                "default": 1.5,
            },
            {
                "name": "target",
                "label": "Target column",
                "type": "text",
                "default": None,
            },
        ],
    },
    {
        "op": "filter_range",
        "label": "Numeric Range Filter",
        "description": "Keep non-null target values within [min_value, max_value].",
        "params": [
            {
                "name": "min_value",
                "label": "Min value",
                "type": "number",
                "default": None,
            },
            {
                "name": "max_value",
                "label": "Max value",
                "type": "number",
                "default": None,
            },
            {
                "name": "target",
                "label": "Target column",
                "type": "text",
                "default": None,
            },
        ],
    },
]


# 回傳工作室可用的內建清理操作清單（給 AI 和畫面挑選）。
def get_step_catalog() -> list[dict[str, Any]]:
    """Return allowlisted composable cleaning operations for Blind AI & UI."""
    return [dict(item) for item in STEP_CATALOG]


# 回傳正式清理流程每一步的標題、說明和程式碼（不含資料）。
def get_pipeline_steps() -> list[dict[str, str]]:
    """Return the title, description, and source of each step in pipeline_steps.py.

    This describes the fixed cleaning flow without any data, so a page can show
    it before a CSV is uploaded.
    """
    return [
        {"title": title, "description": description, "code": inspect.getsource(func)}
        for title, description, func in STEPS
    ]


# 把數值轉成 float，缺值或非有限數轉成 None（不會變成 0）。
def _to_float_or_none(value: Any) -> float | None:
    """Convert a scalar numeric value to float, preserving missingness as None."""
    if value is None or pd.isna(value):
        return None
    converted = float(value)
    if not math.isfinite(converted):
        return None
    return converted


# 如果輸入是檔案物件，先把讀取位置移回開頭。
def _reset_stream_if_needed(source: str | Path | IO[bytes] | IO[str]) -> None:
    """Rewind a seekable file-like object before reading."""
    if hasattr(source, "seek") and callable(source.seek):
        try:
            source.seek(0)
        except (OSError, ValueError):
            pass


# 讀取 CSV，讀不到或格式錯誤時丟出清楚的 ValueError。
def _load_csv(source: str | Path | IO[bytes] | IO[str]) -> pd.DataFrame:
    """Load a CSV from a path or file-like object with clear ValueError messages."""
    _reset_stream_if_needed(source)
    try:
        frame = pd.read_csv(source)
    except pd.errors.EmptyDataError as error:
        raise ValueError("CSV input is empty or missing a header row.") from error
    except (pd.errors.ParserError, UnicodeDecodeError) as error:
        raise ValueError(f"Invalid CSV format: {error}") from error
    except OSError as error:
        raise ValueError(f"Could not read CSV input: {error}") from error

    frame.columns = [str(col).strip() for col in frame.columns]
    if any(col == "" for col in frame.columns):
        raise ValueError("CSV contains an empty column header.")
    if len(set(frame.columns)) != len(frame.columns):
        raise ValueError("CSV contains duplicate column names.")
    return frame


# 找出數值欄位（排除布林欄位）。
def _numeric_columns(frame: pd.DataFrame) -> list[str]:
    """Return numeric column names, excluding boolean columns."""
    return [
        col
        for col in frame.columns
        if is_numeric_dtype(frame[col]) and not is_bool_dtype(frame[col])
    ]


# 確認指定的目標欄位存在且是數值欄位。
def _resolve_target(
    frame: pd.DataFrame, numeric_cols: list[str], target: str | None
) -> str:
    """Resolve and validate a numeric target column name."""
    target_col = target if target is not None else numeric_cols[-1]
    if target_col not in frame.columns:
        raise ValueError(f"Target column '{target_col}' was not found in the CSV.")
    if target_col not in numeric_cols:
        raise ValueError(f"Target column '{target_col}' must be numeric.")
    return target_col


# 檢查工作室（/execute、/export）用的資料：欄位數、列數、目標欄位是否合理。
def _validate_dataframe(
    frame: pd.DataFrame, target: str | None
) -> tuple[list[str], str]:
    """Validate CSV structure, numeric columns, and optional target column."""
    if frame.shape[1] < MIN_COLUMNS:
        raise ValueError(
            f"CSV must contain at least {MIN_COLUMNS} columns; found {frame.shape[1]}."
        )
    if frame.shape[0] < MIN_ROWS:
        raise ValueError(
            f"CSV must contain at least {MIN_ROWS} data rows; found {frame.shape[0]}."
        )

    numeric_cols = _numeric_columns(frame)
    if not numeric_cols:
        raise ValueError("CSV must contain at least one numeric column.")

    for col in numeric_cols:
        values = frame[col].to_numpy(dtype=float, na_value=np.nan)
        if np.isinf(values).any():
            raise ValueError(f"Column '{col}' contains infinite values.")

    return numeric_cols, _resolve_target(frame, numeric_cols, target)


# 整理每個欄位的型別與缺值數等描述資訊（不含任何一列資料）。
def _build_column_metadata(
    frame: pd.DataFrame, numeric_cols: list[str]
) -> list[dict[str, Any]]:
    """Build non-row-level column metadata safe for external inspection."""
    numeric_set = set(numeric_cols)
    return [
        {
            "name": col,
            "role": "numeric" if col in numeric_set else "categorical",
            "missing_count": int(frame[col].isna().sum()),
            "n_unique": int(frame[col].nunique(dropna=True)),
        }
        for col in frame.columns
    ]


# 計算各數值欄位的筆數、平均、標準差、中位數等統計，缺值不補。
def _compute_numeric_summary(
    frame: pd.DataFrame, numeric_cols: list[str]
) -> dict[str, dict[str, int | float | None]]:
    """Compute descriptive statistics for numeric columns without imputing nulls."""
    summary: dict[str, dict[str, int | float | None]] = {}
    for col in numeric_cols:
        series = frame[col]
        non_null = series.dropna()
        count = int(non_null.shape[0])
        summary[col] = {
            "count": count,
            "missing_count": int(series.isna().sum()),
            "mean": _to_float_or_none(non_null.mean()) if count >= 1 else None,
            "std": _to_float_or_none(non_null.std(ddof=1)) if count >= 2 else None,
            "median": _to_float_or_none(non_null.median()) if count >= 1 else None,
        }
    return summary


# 建立流程圖上一個步驟的紀錄：清理前後筆數、刪除數和統計。
def _step_record(
    step: str,
    parameter: str,
    before_count: int,
    frame_after: pd.DataFrame,
    numeric_cols: list[str],
) -> dict[str, Any]:
    """Create one deterministic flowchart step record with aggregate step output."""
    after_count = int(frame_after.shape[0])
    return {
        "step": step,
        "parameter": parameter,
        "rows_before": before_count,
        "rows_removed": before_count - after_count,
        "rows_after": after_count,
        "missing_cells_after": int(frame_after.isna().sum().sum()),
        "step_summary": _compute_numeric_summary(frame_after, numeric_cols),
    }


# 在步驟紀錄上加上標題、說明、程式碼和欄位數變化。
def _attach_step_meta(
    record: dict[str, Any],
    *,
    title: str,
    description: str,
    code: str,
    cols_before: int,
    cols_after: int,
) -> dict[str, Any]:
    """Attach natural-language metadata, source code, and column delta to a step."""
    record.update(
        {
            "title": title,
            "description": description,
            "code": code,
            "cols_before": cols_before,
            "cols_removed": cols_before - cols_after,
            "cols_after": cols_after,
        }
    )
    return record


# 用 IQR 規則刪除目標欄位的離群值，缺值保留。
def _apply_iqr_filter(
    frame: pd.DataFrame, target_col: str, iqr_multiplier: float
) -> tuple[pd.DataFrame, str]:
    """Keep non-null target values within [Q1 - k*IQR, Q3 + k*IQR]; keep nulls."""
    param_label = f"target={target_col}, iqr_x={iqr_multiplier:.2f}"
    series = frame[target_col]
    non_null = series.dropna()
    if non_null.empty:
        return frame, param_label

    q1 = float(non_null.quantile(0.25))
    q3 = float(non_null.quantile(0.75))
    iqr = q3 - q1
    low = q1 - iqr_multiplier * iqr
    high = q3 + iqr_multiplier * iqr
    keep_mask = series.isna() | ((series >= low) & (series <= high))
    return frame.loc[keep_mask].copy(), param_label


# 內建操作：去除文字欄位前後的空白。
def _op_trim_whitespace(
    frame: pd.DataFrame, _numeric_cols: list[str], _spec: dict[str, Any]
) -> tuple[pd.DataFrame, str, str]:
    """Strip leading and trailing whitespace in non-numeric text columns."""
    cleaned = frame.copy()
    for col in cleaned.columns:
        if not is_numeric_dtype(cleaned[col]) and not is_bool_dtype(cleaned[col]):
            cleaned[col] = cleaned[col].map(
                lambda val: val.strip() if isinstance(val, str) else val
            )
    return cleaned, "Trim Whitespace", "strip leading/trailing spaces"


# 內建操作：刪除完全相同的重複列。
def _op_drop_duplicates(
    frame: pd.DataFrame, _numeric_cols: list[str], _spec: dict[str, Any]
) -> tuple[pd.DataFrame, str, str]:
    """Drop exact duplicate rows."""
    return frame.drop_duplicates().copy(), "Deduplication", "drop_duplicates=True"


# 內建操作：刪除缺值比例超過門檻的列。
def _op_drop_missing_rows(
    frame: pd.DataFrame, _numeric_cols: list[str], spec: dict[str, Any]
) -> tuple[pd.DataFrame, str, str]:
    """Drop rows exceeding max_missing_ratio."""
    ratio = float(spec.get("max_missing_ratio", 0.5))
    if not math.isfinite(ratio) or not 0.0 <= ratio <= 1.0:
        raise ValueError(
            "max_missing_ratio must be a finite number between 0.0 and 1.0."
        )
    missing_ratios = frame.isna().sum(axis=1) / float(frame.shape[1])
    return (
        frame.loc[missing_ratios <= ratio].copy(),
        "Missing-Ratio Filter",
        f"max_missing_ratio={ratio:.2f}",
    )


# 內建操作：刪除目標欄位為負值的列，缺值保留。
def _op_drop_negative(
    frame: pd.DataFrame, numeric_cols: list[str], spec: dict[str, Any]
) -> tuple[pd.DataFrame, str, str]:
    """Drop rows with negative values in target while preserving nulls."""
    target_col = _resolve_target(frame, numeric_cols, spec.get("target"))
    series = frame[target_col]
    keep = series.isna() | (series >= 0)
    return (
        frame.loc[keep].copy(),
        "Drop Negative Values",
        f"target={target_col}, >= 0",
    )


# 內建操作：用 IQR 倍數過濾目標欄位的離群值。
def _op_filter_outliers_iqr(
    frame: pd.DataFrame, numeric_cols: list[str], spec: dict[str, Any]
) -> tuple[pd.DataFrame, str, str]:
    """Filter outliers by IQR multiplier on target while keeping nulls."""
    target_col = _resolve_target(frame, numeric_cols, spec.get("target"))
    iqr_mult = float(spec.get("iqr_multiplier", 1.5))
    if not math.isfinite(iqr_mult) or iqr_mult <= 0.0:
        raise ValueError("iqr_multiplier must be a finite number greater than 0.")
    filtered, label = _apply_iqr_filter(frame, target_col, iqr_mult)
    return filtered, "IQR Outlier Filter", label


# 內建操作：只保留目標欄位落在指定範圍內的列，缺值保留。
def _op_filter_range(
    frame: pd.DataFrame, numeric_cols: list[str], spec: dict[str, Any]
) -> tuple[pd.DataFrame, str, str]:
    """Filter target values to [min_value, max_value] while preserving nulls."""
    target_col = _resolve_target(frame, numeric_cols, spec.get("target"))
    raw_min = spec.get("min_value")
    raw_max = spec.get("max_value")
    min_val = None if raw_min is None else float(raw_min)
    max_val = None if raw_max is None else float(raw_max)
    if min_val is not None and not math.isfinite(min_val):
        raise ValueError("min_value must be finite.")
    if max_val is not None and not math.isfinite(max_val):
        raise ValueError("max_value must be finite.")
    if min_val is not None and max_val is not None and min_val > max_val:
        raise ValueError("min_value cannot be greater than max_value.")

    series = frame[target_col]
    keep = series.isna()
    if min_val is not None:
        keep = keep | ((series >= min_val) & (max_val is None or series <= max_val))
    elif max_val is not None:
        keep = keep | (series <= max_val)
    else:
        keep = pd.Series(True, index=frame.index)

    parts = [f"target={target_col}"]
    if min_val is not None:
        parts.append(f"min={min_val:g}")
    if max_val is not None:
        parts.append(f"max={max_val:g}")
    return frame.loc[keep].copy(), "Numeric Range Filter", ", ".join(parts)


STEP_HANDLERS = {
    "trim_whitespace": _op_trim_whitespace,
    "drop_duplicates": _op_drop_duplicates,
    "drop_missing_rows": _op_drop_missing_rows,
    "drop_negative": _op_drop_negative,
    "filter_outliers_iqr": _op_filter_outliers_iqr,
    "filter_range": _op_filter_range,
}


# 檢查 CSV 是否符合 dataset.py 的資料契約，不符合就丟出 ValueError（API 會轉成 422）。
def _validate_contract(frame: pd.DataFrame) -> None:
    """Check the CSV against the dataset contract; raise ValueError if it fails."""
    expected = ", ".join(REQUIRED_COLUMNS)
    missing = [col for col in REQUIRED_COLUMNS if col not in frame.columns]
    if missing:
        raise ValueError(
            f"Missing required column(s): {', '.join(missing)}. "
            f"Expected columns: {expected}."
        )
    unexpected = [col for col in frame.columns if col not in REQUIRED_COLUMNS]
    if unexpected:
        raise ValueError(
            f"Unexpected column(s): {', '.join(unexpected)}. "
            f"Expected columns: {expected}."
        )
    if frame.shape[0] < 1:
        raise ValueError("CSV has a header row but no data rows.")

    for col in NUMERIC_COLUMNS:
        series = frame[col]
        if is_bool_dtype(series):
            raise ValueError(f"Column '{col}' must be numeric, not true/false.")
        if not is_numeric_dtype(series):
            converted = pd.to_numeric(series, errors="coerce")
            bad = series[converted.isna() & series.notna()]
            raise ValueError(
                f"Column '{col}' must be numeric; found {bad.iloc[0]!r} "
                f"in data row {int(bad.index[0]) + 1}."
            )
        values = series.to_numpy(dtype=float, na_value=np.nan)
        if np.isinf(values).any():
            raise ValueError(f"Column '{col}' contains infinite values.")


# 執行一個清理步驟，失敗或沒有回傳 DataFrame 時轉成清楚的 ValueError。
def _apply_step(
    number: int,
    title: str,
    func: Callable[[pd.DataFrame], pd.DataFrame],
    frame: pd.DataFrame,
) -> pd.DataFrame:
    """Run one cleaning step on a copy of frame; report any failure as ValueError."""
    try:
        result = func(frame.copy())
    except Exception as error:  # pylint: disable=broad-exception-caught
        # Step code comes from the studio, so any exception it raises on this
        # input is reported as invalid input (HTTP 422) naming the step.
        raise ValueError(
            f"Cleaning step {number} ({title}) failed: "
            f"{type(error).__name__}: {error}"
        ) from error
    if not isinstance(result, pd.DataFrame):
        raise ValueError(
            f"Cleaning step {number} ({title}) must return a DataFrame, "
            f"not {type(result).__name__}."
        )
    return result


# 依科別（GROUP_COLUMN）計算帳單金額的筆數、缺值數、總和、平均、中位數。
def _group_summary(frame: pd.DataFrame) -> dict[str, Any]:
    """Summarise VALUE_COLUMN per GROUP_COLUMN; missing values are not zeros."""
    rows: list[dict[str, Any]] = []
    if GROUP_COLUMN in frame.columns and VALUE_COLUMN in frame.columns:
        for name, group in frame.groupby(GROUP_COLUMN, dropna=False, sort=True):
            values = group[VALUE_COLUMN]
            non_null = values.dropna()
            count = int(non_null.shape[0])
            rows.append(
                {
                    GROUP_COLUMN: None if pd.isna(name) else str(name),
                    "n_rows": int(group.shape[0]),
                    "count": count,
                    "missing_count": int(values.isna().sum()),
                    "total": _to_float_or_none(non_null.sum()) if count else None,
                    "mean": _to_float_or_none(non_null.mean()) if count else None,
                    "median": (_to_float_or_none(non_null.median()) if count else None),
                    "min": _to_float_or_none(non_null.min()) if count else None,
                    "max": _to_float_or_none(non_null.max()) if count else None,
                }
            )
    return {"group_column": GROUP_COLUMN, "value_column": VALUE_COLUMN, "rows": rows}


# 核心流程：讀 CSV、檢查欄位、依序跑完所有清理步驟，回傳清理後資料和摘要。
def run_clean_pipeline(
    source: str | Path | IO[bytes] | IO[str],
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Validate a CSV, run every cleaning step, and return (cleaned, summary)."""
    frame = _load_csv(source)
    _validate_contract(frame)

    n_initial, c_initial = int(frame.shape[0]), int(frame.shape[1])
    steps = [
        _attach_step_meta(
            _step_record(
                "1. Raw Input",
                "Validated CSV",
                n_initial,
                frame,
                _numeric_columns(frame),
            ),
            title="原始資料輸入",
            description="載入原始 CSV，檢查欄位名稱與數值欄位型別。",
            code="# 原始 CSV 資料輸入",
            cols_before=c_initial,
            cols_after=c_initial,
        )
    ]

    current = frame
    for number, (title, description, func) in enumerate(STEPS, start=1):
        n_before, c_before = int(current.shape[0]), int(current.shape[1])
        current = _apply_step(number, title, func, current)
        steps.append(
            _attach_step_meta(
                _step_record(
                    f"{number + 1}. {title}",
                    description,
                    n_before,
                    current,
                    _numeric_columns(current),
                ),
                title=title,
                description=description,
                code=inspect.getsource(func),
                cols_before=c_before,
                cols_after=int(current.shape[1]),
            )
        )

    n_final = int(current.shape[0])
    summary = {
        "privacy_policy": dict(PRIVACY_POLICY),
        "dataset": get_dataset_contract(),
        "metadata": {
            "n_rows_before": n_initial,
            "n_rows_after": n_final,
            "total_rows_removed": n_initial - n_final,
            "n_cols": int(current.shape[1]),
            "raw_rows_exposed": 0,
            "columns": _build_column_metadata(current, _numeric_columns(current)),
        },
        "flowchart_steps": steps,
        "before_summary": steps[0]["step_summary"],
        "after_summary": steps[-1]["step_summary"],
        "group_summary": _group_summary(current),
    }
    return current, summary


# CLI 和 POST /predict 共用的處理函式：只回傳摘要 JSON，不含資料列。
def clean_private_csv(source: str | Path | IO[bytes] | IO[str]) -> dict[str, Any]:
    """Clean a hospital billing CSV and return the JSON-safe summary.

    This is the processing function behind both the CLI and POST /predict.
    Raises ValueError with a clear message when the input is invalid.
    """
    _, summary = run_clean_pipeline(source)
    return summary
