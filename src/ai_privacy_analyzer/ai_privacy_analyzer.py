"""Core deterministic CSV data cleaning module for blind AI workflows.

This module knows nothing about HTTP or Streamlit. It validates CSV inputs and
cleaning parameters, executes either the default 4-step pipeline or an explicit
composable pipeline of allowlisted steps, preserves missing values (NaN/None)
without imputing zeros, and returns only safe metadata and aggregate summaries.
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
    """Deterministic configuration parameters for the default cleaning pipeline."""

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


def get_parameter_schema() -> list[dict[str, Any]]:
    """Return parameter descriptors so the frontend can render dynamic controls."""
    return [dict(item) for item in PARAMETER_SCHEMA]


def get_step_catalog() -> list[dict[str, Any]]:
    """Return allowlisted composable cleaning operations for Blind AI & UI."""
    return [dict(item) for item in STEP_CATALOG]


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


def _op_drop_duplicates(
    frame: pd.DataFrame, _numeric_cols: list[str], _spec: dict[str, Any]
) -> tuple[pd.DataFrame, str, str]:
    """Drop exact duplicate rows."""
    return frame.drop_duplicates().copy(), "Deduplication", "drop_duplicates=True"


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


def _op_filter_outliers_iqr(
    frame: pd.DataFrame, numeric_cols: list[str], spec: dict[str, Any]
) -> tuple[pd.DataFrame, str, str]:
    """Filter outliers by IQR multiplier on target while keeping nulls."""
    target_col = _resolve_target(frame, numeric_cols, spec.get("target"))
    iqr_mult = float(spec.get("iqr_multiplier", 1.5))
    if not math.isfinite(iqr_mult) or iqr_mult <= 0.0:
        raise ValueError("iqr_multiplier must be a finite number greater than 0.")
    cfg = CleaningConfig(iqr_multiplier=iqr_mult, target=target_col)
    filtered, label = _apply_outlier_and_range_filter(frame, target_col, cfg)
    return filtered, "IQR Outlier Filter", label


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


def _run_composable_pipeline(
    frame: pd.DataFrame,
    numeric_cols: list[str],
    pipeline: list[dict[str, Any]],
) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    """Execute an ordered list of allowlisted pipeline operations."""
    n_initial = int(frame.shape[0])
    steps = [
        _step_record("1. Raw Input", "Validated CSV", n_initial, frame, numeric_cols)
    ]
    current = frame.copy()

    for idx, spec in enumerate(pipeline, start=2):
        if not isinstance(spec, dict) or spec.get("op") not in STEP_HANDLERS:
            raise ValueError(f"Unsupported pipeline operation: {spec!r}")
        handler = STEP_HANDLERS[spec["op"]]
        n_before = int(current.shape[0])
        current, title, param_label = handler(current, numeric_cols, spec)
        steps.append(
            _step_record(
                f"{idx}. {title}", param_label, n_before, current, numeric_cols
            )
        )
    return current, steps


def _run_cleaning_steps(
    frame: pd.DataFrame,
    numeric_cols: list[str],
    target_col: str,
    cfg: CleaningConfig,
) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    """Run the default 4-step deterministic cleaning pipeline."""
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
    return current, [step_1, step_2, step_3, step_4]


def run_pipeline_with_frame(
    source: str | Path | IO[bytes] | IO[str],
    config: CleaningConfig | None = None,
    pipeline: list[dict[str, Any]] | None = None,
    **overrides: Any,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Run cleaning and return both the final cleaned DataFrame and safe summary."""
    cfg = replace(config or CleaningConfig(), **overrides)
    if pipeline is None:
        _validate_parameters(cfg)

    frame = _load_csv(source)
    numeric_cols, target_col = _validate_dataframe(frame, cfg.target)
    resolved_cfg = replace(cfg, target=target_col)

    if pipeline is None:
        cleaned_frame, steps = _run_cleaning_steps(
            frame, numeric_cols, target_col, resolved_cfg
        )
    else:
        cleaned_frame, steps = _run_composable_pipeline(frame, numeric_cols, pipeline)

    n_initial = int(frame.shape[0])
    n_final = int(steps[-1]["rows_after"])
    summary = {
        "privacy_policy": {
            "raw_data_isolated": True,
            "ai_blind_mode": True,
            "raw_rows_exposed": 0,
        },
        "parameters": asdict(resolved_cfg),
        "pipeline": list(pipeline) if pipeline is not None else None,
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
    return cleaned_frame, summary


def clean_private_csv(
    source: str | Path | IO[bytes] | IO[str],
    config: CleaningConfig | None = None,
    pipeline: list[dict[str, Any]] | None = None,
    **overrides: Any,
) -> dict[str, Any]:
    """Validate and deterministically clean a CSV without exposing raw rows."""
    _, summary = run_pipeline_with_frame(
        source, config=config, pipeline=pipeline, **overrides
    )
    return summary
