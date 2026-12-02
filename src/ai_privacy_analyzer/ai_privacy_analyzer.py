"""Core privacy-preserving statistical CSV analysis module.

This module knows nothing about HTTP or Streamlit. It validates uploaded CSV
inputs, extracts non-row-level metadata, and runs only allowlisted statistical
functions while excluding raw rows, fitted values, and residuals.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import IO, Any

import numpy as np
import pandas as pd
from pandas.api.types import is_bool_dtype, is_numeric_dtype

MIN_COLUMNS = 2
MIN_ROWS = 5
MAX_AUTO_GROUP_CARDINALITY = 20
ALLOWED_FUNCTIONS = [
    "numeric_summary",
    "group_summary",
    "linear_regression",
]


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


def _validate_dataframe(
    frame: pd.DataFrame,
    target: str | None,
    group_by: str | None,
) -> tuple[list[str], str, str | None]:
    """Validate structure, numeric columns, and optional column arguments."""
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

    group_col = _resolve_group_column(frame, numeric_cols, group_by)
    return numeric_cols, target_col, group_col


def _resolve_group_column(
    frame: pd.DataFrame,
    numeric_cols: list[str],
    group_by: str | None,
) -> str | None:
    """Resolve explicit or default low-cardinality categorical grouping column."""
    if group_by is not None:
        if group_by not in frame.columns:
            raise ValueError(f"Group-by column '{group_by}' was not found in the CSV.")
        return group_by

    for col in frame.columns:
        if col in numeric_cols:
            continue
        n_unique = int(frame[col].nunique(dropna=True))
        if 2 <= n_unique <= MAX_AUTO_GROUP_CARDINALITY:
            return col
    return None


def _build_metadata(frame: pd.DataFrame, numeric_cols: list[str]) -> dict[str, Any]:
    """Build non-row-level schema metadata safe for external AI inspection."""
    numeric_set = set(numeric_cols)
    columns_info = []
    for col in frame.columns:
        columns_info.append(
            {
                "name": col,
                "role": "numeric" if col in numeric_set else "categorical",
                "missing_count": int(frame[col].isna().sum()),
                "n_unique": int(frame[col].nunique(dropna=True)),
            }
        )
    return {
        "n_rows": int(frame.shape[0]),
        "n_cols": int(frame.shape[1]),
        "raw_rows_exposed": 0,
        "columns": columns_info,
    }


def _compute_numeric_summary(
    frame: pd.DataFrame, numeric_cols: list[str]
) -> dict[str, dict[str, int | float | None]]:
    """Compute descriptive statistics for every numeric column without imputing."""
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


def _compute_group_summary(
    frame: pd.DataFrame,
    group_col: str | None,
    target_col: str,
) -> dict[str, Any] | None:
    """Compute deterministic per-group summary statistics on target_col."""
    if group_col is None:
        return None

    subset = frame[[group_col, target_col]].dropna(subset=[group_col]).copy()
    if subset.empty:
        return None

    subset["_group_key"] = subset[group_col].astype(str)
    groups = []
    for key in sorted(subset["_group_key"].unique()):
        group_series = subset.loc[subset["_group_key"] == key, target_col]
        non_null = group_series.dropna()
        non_null_count = int(non_null.shape[0])
        groups.append(
            {
                "group": key,
                "count": int(group_series.shape[0]),
                "non_null_target_count": non_null_count,
                "mean": (
                    _to_float_or_none(non_null.mean()) if non_null_count >= 1 else None
                ),
                "std": (
                    _to_float_or_none(non_null.std(ddof=1))
                    if non_null_count >= 2
                    else None
                ),
            }
        )

    return {
        "group_column": group_col,
        "target_column": target_col,
        "groups": groups,
    }


def _fit_ols(
    y_vec: np.ndarray, x_mat: np.ndarray
) -> tuple[np.ndarray, float | None, float]:
    """Fit OLS with an intercept and return (beta, r_squared, rmse)."""
    n_obs = y_vec.shape[0]
    design = np.column_stack([np.ones(n_obs, dtype=float), x_mat])
    beta, _, _, _ = np.linalg.lstsq(design, y_vec, rcond=None)
    ss_res = float(np.sum((y_vec - (design @ beta)) ** 2))
    ss_tot = float(np.sum((y_vec - np.mean(y_vec)) ** 2))
    r_squared = None if ss_tot == 0.0 else float(1.0 - (ss_res / ss_tot))
    rmse = float(np.sqrt(ss_res / n_obs))
    return beta, r_squared, rmse


def _compute_linear_regression(
    frame: pd.DataFrame,
    numeric_cols: list[str],
    target_col: str,
) -> dict[str, Any] | None:
    """Fit OLS regression and return only aggregate parameters (no residuals)."""
    feature_cols = [col for col in numeric_cols if col != target_col]
    if not feature_cols:
        return None

    clean = frame[[target_col] + feature_cols].dropna()
    n_obs = int(clean.shape[0])
    if n_obs < len(feature_cols) + 2:
        return None

    beta, r_squared, rmse = _fit_ols(
        clean[target_col].to_numpy(dtype=float),
        clean[feature_cols].to_numpy(dtype=float),
    )
    coefficients = {
        feat: float(coef) for feat, coef in zip(feature_cols, beta[1:].tolist())
    }
    return {
        "target": target_col,
        "features": feature_cols,
        "n_obs": n_obs,
        "intercept": float(beta[0]),
        "coefficients": coefficients,
        "r_squared": r_squared,
        "rmse": rmse,
    }


def analyze_private_csv(
    source: str | Path | IO[bytes] | IO[str],
    target: str | None = None,
    group_by: str | None = None,
) -> dict[str, Any]:
    """Validate a CSV and return privacy-preserving metadata and statistics."""
    frame = _load_csv(source)
    numeric_cols, target_col, group_col = _validate_dataframe(frame, target, group_by)

    return {
        "privacy_policy": {
            "raw_data_isolated": True,
            "fitted_values_excluded": True,
            "residuals_excluded": True,
            "allowed_functions": list(ALLOWED_FUNCTIONS),
        },
        "metadata": _build_metadata(frame, numeric_cols),
        "numeric_summary": _compute_numeric_summary(frame, numeric_cols),
        "group_summary": _compute_group_summary(frame, group_col, target_col),
        "linear_regression": _compute_linear_regression(
            frame, numeric_cols, target_col
        ),
    }
