"""Core deterministic CSV data cleaning module for blind AI workflows.

This module knows nothing about HTTP or Streamlit. It validates CSV inputs and
cleaning parameters, runs four deterministic cleaning steps, preserves missing
values (NaN/None) without imputing zeros, and returns only safe schema metadata,
flowchart step counts, per-step aggregate summaries, and before/after statistics.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import IO, Any

import numpy as np
import pandas as pd
from pandas.api.types import is_bool_dtype, is_numeric_dtype

MIN_COLUMNS = 2
MIN_ROWS = 5


@dataclass(frozen=True)
class CleaningConfig:
    """Deterministic configuration parameters for the 4-step cleaning pipeline."""

    drop_duplicates: bool = True
    max_missing_ratio: float = 0.5
    iqr_multiplier: float = 1.5
    min_value: float | None = None
    max_value: float | None = None
    target: str | None = None


PARAMETER_SCHEMA: list[dict[str, Any]] = [
    {
        "name": "drop_duplicates",
        "label": "Drop duplicate rows",
        "type": "bool",
        "default": True,
        "help": "Remove exact duplicate rows before missing-ratio filtering.",
    },
    {
        "name": "max_missing_ratio",
        "label": "Max missing ratio per row",
        "type": "slider",
        "min": 0.0,
        "max": 1.0,
        "step": 0.05,
        "default": 0.5,
        "help": "Drop rows whose missing-column fraction exceeds this limit.",
    },
    {
        "name": "iqr_multiplier",
        "label": "IQR outlier multiplier",
        "type": "slider",
        "min": 0.5,
        "max": 5.0,
        "step": 0.1,
        "default": 1.5,
        "help": "Keep non-null target values within [Q1 - k*IQR, Q3 + k*IQR].",
    },
    {
        "name": "min_value",
        "label": "Min value bound (optional)",
        "type": "number",
        "default": None,
        "help": "Optional lower bound on the target column.",
    },
    {
        "name": "max_value",
        "label": "Max value bound (optional)",
        "type": "number",
        "default": None,
        "help": "Optional upper bound on the target column.",
    },
    {
        "name": "target",
        "label": "Target numeric column (optional)",
        "type": "text",
        "default": None,
        "help": (
            "Numeric column used for outlier filtering "
            "(defaults to last numeric column)."
        ),
    },
]


def get_parameter_schema() -> list[dict[str, Any]]:
    """Return parameter descriptors so the frontend can render dynamic controls."""
    return [dict(item) for item in PARAMETER_SCHEMA]


def _to_float_or_none(value: Any) -> float | None:
    """Convert a scalar numeric value to float, preserving missingness as None."""
    if value is None or pd.isna(value):
        return None
    converted = float(value)
    if not math.isfinite(converted):
        return None
    return converted


def _reset_stream_if_needed(source: str | Path | IO[bytes] | IO[str]) -> None:
    """Rewind a seekable file-like object before reading."""
    if hasattr(source, "seek") and callable(source.seek):
        try:
            source.seek(0)
        except (OSError, ValueError):
            pass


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


def _numeric_columns(frame: pd.DataFrame) -> list[str]:
    """Return numeric column names, excluding boolean columns."""
    return [
        col
        for col in frame.columns
        if is_numeric_dtype(frame[col]) and not is_bool_dtype(frame[col])
    ]


def _validate_parameters(cfg: CleaningConfig) -> None:
    """Validate cleaning parameter bounds before touching data."""
    if (
        not math.isfinite(cfg.max_missing_ratio)
        or not 0.0 <= cfg.max_missing_ratio <= 1.0
    ):
        raise ValueError(
            "max_missing_ratio must be a finite number between 0.0 and 1.0."
        )
    if not math.isfinite(cfg.iqr_multiplier) or cfg.iqr_multiplier <= 0.0:
        raise ValueError("iqr_multiplier must be a finite number greater than 0.")
    if cfg.min_value is not None and not math.isfinite(cfg.min_value):
        raise ValueError("min_value must be finite.")
    if cfg.max_value is not None and not math.isfinite(cfg.max_value):
        raise ValueError("max_value must be finite.")
    if (
        cfg.min_value is not None
        and cfg.max_value is not None
        and cfg.min_value > cfg.max_value
    ):
        raise ValueError("min_value cannot be greater than max_value.")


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

    target_col = target if target is not None else numeric_cols[-1]
    if target_col not in frame.columns:
        raise ValueError(f"Target column '{target_col}' was not found in the CSV.")
    if target_col not in numeric_cols:
        raise ValueError(f"Target column '{target_col}' must be numeric.")
    return numeric_cols, target_col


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


def _apply_outlier_and_range_filter(
    frame: pd.DataFrame, target_col: str, cfg: CleaningConfig
) -> tuple[pd.DataFrame, str]:
    """Filter target_col outliers via IQR and optional min/max while keeping nulls."""
    param_parts = [f"target={target_col}", f"iqr_x={cfg.iqr_multiplier:.2f}"]
    if cfg.min_value is not None:
        param_parts.append(f"min={cfg.min_value:g}")
    if cfg.max_value is not None:
        param_parts.append(f"max={cfg.max_value:g}")
    param_label = ", ".join(param_parts)

    series = frame[target_col]
    non_null = series.dropna()
    if non_null.empty:
        return frame, param_label

    q1 = float(non_null.quantile(0.25))
    q3 = float(non_null.quantile(0.75))
    iqr = q3 - q1
    eff_low = q1 - cfg.iqr_multiplier * iqr
    eff_high = q3 + cfg.iqr_multiplier * iqr
    if cfg.min_value is not None:
        eff_low = max(eff_low, cfg.min_value)
    if cfg.max_value is not None:
        eff_high = min(eff_high, cfg.max_value)

    keep_mask = series.isna() | ((series >= eff_low) & (series <= eff_high))
    return frame.loc[keep_mask].copy(), param_label


def _run_cleaning_steps(
    frame: pd.DataFrame,
    numeric_cols: list[str],
    target_col: str,
    cfg: CleaningConfig,
) -> list[dict[str, Any]]:
    """Run the 4 deterministic cleaning steps and collect flowchart step records."""
    n_initial = int(frame.shape[0])
    step_1 = _step_record(
        "1. Raw Input", "Validated CSV", n_initial, frame, numeric_cols
    )

    current = frame.drop_duplicates().copy() if cfg.drop_duplicates else frame.copy()
    step_2 = _step_record(
        "2. Deduplication",
        f"drop_duplicates={cfg.drop_duplicates}",
        n_initial,
        current,
        numeric_cols,
    )

    n_before_missing = int(current.shape[0])
    missing_ratios = current.isna().sum(axis=1) / float(current.shape[1])
    current = current.loc[missing_ratios <= cfg.max_missing_ratio].copy()
    step_3 = _step_record(
        "3. Missing-Ratio Filter",
        f"max_missing_ratio={cfg.max_missing_ratio:.2f}",
        n_before_missing,
        current,
        numeric_cols,
    )

    n_before_outlier = int(current.shape[0])
    current, outlier_param = _apply_outlier_and_range_filter(current, target_col, cfg)
    step_4 = _step_record(
        "4. Outlier & Range Filter",
        outlier_param,
        n_before_outlier,
        current,
        numeric_cols,
    )
    return [step_1, step_2, step_3, step_4]


def clean_private_csv(
    source: str | Path | IO[bytes] | IO[str],
    config: CleaningConfig | None = None,
    **overrides: Any,
) -> dict[str, Any]:
    """Validate and deterministically clean a CSV without exposing raw rows."""
    cfg = replace(config or CleaningConfig(), **overrides)
    _validate_parameters(cfg)

    frame = _load_csv(source)
    numeric_cols, target_col = _validate_dataframe(frame, cfg.target)
    resolved_cfg = replace(cfg, target=target_col)
    steps = _run_cleaning_steps(frame, numeric_cols, target_col, resolved_cfg)

    n_initial = int(frame.shape[0])
    n_final = int(steps[-1]["rows_after"])
    return {
        "privacy_policy": {
            "raw_data_isolated": True,
            "ai_blind_mode": True,
            "raw_rows_exposed": 0,
        },
        "parameters": asdict(resolved_cfg),
        "metadata": {
            "n_rows_before": n_initial,
            "n_rows_after": n_final,
            "total_rows_removed": n_initial - n_final,
            "n_cols": int(frame.shape[1]),
            "raw_rows_exposed": 0,
            "columns": _build_column_metadata(frame, numeric_cols),
        },
        "flowchart_steps": steps,
        "before_summary": steps[0]["step_summary"],
        "after_summary": steps[-1]["step_summary"],
    }
