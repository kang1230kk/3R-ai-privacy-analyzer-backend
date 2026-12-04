"""Restricted AST-validated pandas executor for pipeline steps and data commands."""

from __future__ import annotations

import ast
import base64
import builtins
import contextlib
import io
import math
import threading
from pathlib import Path
from typing import IO, Any

import matplotlib
import numpy as np
import pandas as pd

from ai_privacy_analyzer.ai_privacy_analyzer import (
    STEP_HANDLERS,
    _build_column_metadata,
    _compute_numeric_summary,
    _load_csv,
    _numeric_columns,
    _step_record,
    _validate_dataframe,
    run_pipeline_with_frame,
)

ALLOWED_IMPORT_MODULES: frozenset[str] = frozenset(
    {
        "collections",
        "datetime",
        "decimal",
        "fractions",
        "functools",
        "itertools",
        "json",
        "math",
        "matplotlib",
        "numpy",
        "pandas",
        "re",
        "scipy",
        "seaborn",
        "sklearn",
        "statistics",
        "string",
        "unicodedata",
    }
)


def _is_allowed_module_name(mod_name: str) -> bool:
    """Verify a module path uses an allowlisted top-level package without privates."""
    if not mod_name:
        return False
    parts = mod_name.split(".")
    if any(not p or p.startswith("_") for p in parts):
        return False
    return parts[0] in ALLOWED_IMPORT_MODULES


def _safe_import(
    name: str,
    globals_dict: dict[str, Any] | None = None,
    locals_dict: dict[str, Any] | None = None,
    fromlist: tuple[str, ...] = (),
    level: int = 0,
) -> Any:
    """Runtime-enforced import allowlist for data-cleaning and analysis packages."""
    if level != 0 or not _is_allowed_module_name(name):
        raise ImportError(f"Disallowed import module: {name}")
    for item in fromlist or ():
        if not isinstance(item, str) or item.startswith("_"):
            raise ImportError(f"Disallowed import target: {name}.{item}")
    return builtins.__import__(name, globals_dict, locals_dict, fromlist, level)


SAFE_BUILTINS: dict[str, Any] = {
    "__import__": _safe_import,
    "abs": abs,
    "all": all,
    "any": any,
    "bool": bool,
    "chr": chr,
    "dict": dict,
    "divmod": divmod,
    "enumerate": enumerate,
    "filter": filter,
    "float": float,
    "format": format,
    "int": int,
    "isinstance": isinstance,
    "issubclass": issubclass,
    "iter": iter,
    "len": len,
    "list": list,
    "map": map,
    "max": max,
    "min": min,
    "next": next,
    "ord": ord,
    "pow": pow,
    "print": builtins.print,
    "range": range,
    "repr": repr,
    "reversed": reversed,
    "round": round,
    "set": set,
    "slice": slice,
    "sorted": sorted,
    "str": str,
    "sum": sum,
    "tuple": tuple,
    "zip": zip,
}

FORBIDDEN_NAMES = {
    "__import__",
    "eval",
    "exec",
    "compile",
    "open",
    "input",
    "getattr",
    "setattr",
    "delattr",
    "globals",
    "locals",
    "vars",
    "breakpoint",
    "exit",
    "quit",
    "help",
    "dir",
    "memoryview",
    "object",
    "type",
}

PLOT_LOCK = threading.Lock()


def _plotting_modules() -> tuple[Any, Any]:
    """Return headless matplotlib.pyplot and seaborn configured for PNG capture."""
    matplotlib.use("Agg")
    import seaborn as sns  # pylint: disable=import-outside-toplevel
    from matplotlib import pyplot as plt  # pylint: disable=import-outside-toplevel

    plt.rcParams["axes.unicode_minus"] = False
    return plt, sns


def _capture_figures(plt: Any) -> list[str]:
    """Render all open matplotlib figures into base64-encoded PNG strings."""
    images: list[str] = []
    for fig_num in plt.get_fignums():
        fig = plt.figure(fig_num)
        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=130, bbox_inches="tight")
        images.append(base64.b64encode(buf.getvalue()).decode("ascii"))
    return images


def _is_plot_object(value: Any) -> bool:
    """Detect matplotlib/seaborn return objects so charts render without raw repr."""
    mod = type(value).__module__ or ""
    if mod.startswith(("matplotlib", "seaborn")):
        return True
    if isinstance(value, np.ndarray) and value.size > 0:
        return (type(value.flat[0]).__module__ or "").startswith("matplotlib")
    if isinstance(value, list) and value:
        return (type(value[0]).__module__ or "").startswith("matplotlib")
    return False


def _validate_ast(tree: ast.AST) -> None:
    """Enforce allowlisted imports, no private/dunder attrs, and no unsafe builtins."""
    for node in ast.walk(tree):
        if isinstance(node, (ast.Global, ast.Nonlocal)):
            raise ValueError(
                f"Disallowed operation in data command: {type(node).__name__}"
            )
        if isinstance(node, ast.Import):
            for alias in node.names:
                if not _is_allowed_module_name(alias.name):
                    raise ValueError(f"Disallowed import in data command: {alias.name}")
        if isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if node.level != 0 or not _is_allowed_module_name(mod):
                raise ValueError(f"Disallowed import in data command: {mod or '.'}")
            for alias in node.names:
                if alias.name == "*" or alias.name.startswith("_"):
                    raise ValueError(
                        f"Disallowed import target in data command: {alias.name}"
                    )
        if isinstance(node, ast.Attribute) and node.attr.startswith("_"):
            raise ValueError(
                f"Disallowed private attribute in data command: {node.attr}"
            )
        if isinstance(node, ast.Name) and node.id in FORBIDDEN_NAMES:
            raise ValueError(f"Disallowed identifier in data command: {node.id}")


def _json_scalar(value: Any) -> Any:
    """Convert numpy/pandas scalars and nulls to JSON-safe Python primitives."""
    result: Any
    if value is None or isinstance(value, (bool, np.bool_)):
        result = bool(value) if value is not None else None
    elif isinstance(value, (int, np.integer)):
        result = int(value)
    elif isinstance(value, (float, np.floating)):
        num = float(value)
        result = num if math.isfinite(num) else None
    else:
        try:
            is_missing = bool(pd.isna(value))
        except (TypeError, ValueError):
            is_missing = False
        if is_missing:
            result = None
        else:
            result = value if isinstance(value, str) else str(value)
    return result


def _frame_to_table(frame: pd.DataFrame, max_rows: int) -> dict[str, Any]:
    """Serialize a DataFrame preview into columns and JSON-safe row dicts."""
    safe_limit = max(1, min(int(max_rows), 1000))
    total_rows = int(frame.shape[0])
    head_df = frame.head(safe_limit)
    columns = [str(col) for col in head_df.columns]
    rows: list[dict[str, Any]] = []
    for raw_row in head_df.itertuples(index=False, name=None):
        rows.append(
            {col_name: _json_scalar(cell) for col_name, cell in zip(columns, raw_row)}
        )
    return {
        "columns": columns,
        "rows": rows,
        "total_rows": total_rows,
        "truncated": total_rows > safe_limit,
    }


def _format_execution_result(
    value: Any,
    stdout_text: str,
    code: str,
    max_rows: int,
    images: list[str] | None = None,
) -> dict[str, Any]:
    """Convert Python execution output (tables, text, charts) into a JSON payload."""
    img_list = list(images or [])
    base: dict[str, Any] = {
        "ok": True,
        "code": code,
        "stdout": stdout_text,
        "result_type": "none",
        "columns": [],
        "rows": [],
        "shape": None,
        "text": "",
        "images": img_list,
        "error": None,
    }
    if isinstance(value, pd.Series):
        value = value.reset_index()
    if isinstance(value, pd.DataFrame):
        table = _frame_to_table(value, max_rows)
        base.update(
            {
                "result_type": "table",
                "columns": table["columns"],
                "rows": table["rows"],
                "shape": [int(value.shape[0]), int(value.shape[1])],
            }
        )
    elif value is not None and not (img_list and _is_plot_object(value)):
        base.update({"result_type": "text", "text": str(value)})
    elif img_list:
        base["result_type"] = "image"
    return base


def _run_user_code(
    cleaned_df: pd.DataFrame, code: str, max_rows: int
) -> dict[str, Any]:
    """Parse, validate, and execute restricted pandas/plotting code on cleaned_df."""
    stripped = code.strip()
    try:
        tree = ast.parse(stripped, mode="exec")
    except SyntaxError as error:
        return {
            "ok": False,
            "code": stripped,
            "stdout": "",
            "result_type": "none",
            "columns": [],
            "rows": [],
            "shape": None,
            "text": "",
            "images": [],
            "error": f"SyntaxError: {error}",
        }

    _validate_ast(tree)

    if tree.body and isinstance(tree.body[-1], ast.Expr):
        assign = ast.Assign(
            targets=[ast.Name(id="_last_expr", ctx=ast.Store())],
            value=tree.body[-1].value,
        )
        tree.body[-1] = assign
        ast.fix_missing_locations(tree)

    compiled = compile(tree, "<blind_command>", "exec")
    plt, sns = _plotting_modules()
    namespace: dict[str, Any] = {
        "__builtins__": SAFE_BUILTINS,
        "df": cleaned_df.copy(),
        "pd": pd,
        "np": np,
        "plt": plt,
        "sns": sns,
    }
    stdout_buf = io.StringIO()
    with PLOT_LOCK:
        plt.close("all")
        try:
            with contextlib.redirect_stdout(stdout_buf):
                exec(compiled, namespace, namespace)  # pylint: disable=exec-used
            images = _capture_figures(plt)
        except Exception as error:  # pylint: disable=broad-exception-caught
            return {
                "ok": False,
                "code": stripped,
                "stdout": stdout_buf.getvalue().strip(),
                "result_type": "none",
                "columns": [],
                "rows": [],
                "shape": None,
                "text": "",
                "images": [],
                "error": f"{type(error).__name__}: {error}",
            }
        finally:
            plt.close("all")

    value = (
        namespace["result"] if "result" in namespace else namespace.get("_last_expr")
    )
    return _format_execution_result(
        value, stdout_buf.getvalue().strip(), stripped, max_rows, images=images
    )


def _builtin_step_meta(spec: dict[str, Any]) -> tuple[str, str]:
    """Return a readable description and equivalent pandas code for built-in ops."""
    op = str(spec.get("op", ""))
    target = spec.get("target")
    t_ref = repr(target) if target else "df.select_dtypes('number').columns[-1]"
    ratio = float(spec.get("max_missing_ratio", 0.5))
    iqr_k = float(spec.get("iqr_multiplier", 1.5))
    min_v, max_v = spec.get("min_value"), spec.get("max_value")
    mapping = {
        "trim_whitespace": (
            "移除所有文字欄位前後多餘空白字元。",
            "for c in df.select_dtypes(exclude=['number', 'bool']).columns:\n"
            "    df[c] = df[c].map(lambda v: v.strip() if isinstance(v, str) else v)",
        ),
        "drop_duplicates": (
            "移除完全重複的資料列。",
            "df = df.drop_duplicates().copy()",
        ),
        "drop_missing_rows": (
            f"移除缺失欄位比例超過 {ratio:.0%} 的資料列。",
            f"ratio = {ratio}\n" "df = df.loc[df.isna().mean(axis=1) <= ratio].copy()",
        ),
        "drop_negative": (
            f"移除目標數值欄位（{target or '預設數值欄'}）小於 0 的資料列，保留 NA。",
            f"col = {t_ref}\ndf = df.loc[df[col].isna() | (df[col] >= 0)].copy()",
        ),
        "filter_outliers_iqr": (
            f"以 IQR × {iqr_k:g} 過濾離群值，保留 NA。",
            f"col = {t_ref}\nk = {iqr_k}\n"
            "q1, q3 = df[col].quantile(0.25), df[col].quantile(0.75)\n"
            "iqr = q3 - q1\n"
            "keep = df[col].isna() | df[col].between(q1 - k * iqr, q3 + k * iqr)\n"
            "df = df.loc[keep].copy()",
        ),
        "filter_range": (
            f"保留目標數值欄位位於 [{min_v}, {max_v}] 區間內的資料列。",
            f"col = {t_ref}\n"
            f"low, high = {min_v!r}, {max_v!r}\n"
            "mask = df[col].isna() | ("
            "(True if low is None else df[col] >= low) & "
            "(True if high is None else df[col] <= high))\n"
            "df = df.loc[mask].copy()",
        ),
    }
    return mapping.get(op, ("執行資料清理步驟。", f"# op: {op}"))


def _run_custom_step(frame: pd.DataFrame, code: str) -> pd.DataFrame:
    """Validate AST and execute a custom pandas transformation returning a DataFrame."""
    stripped = code.strip()
    if not stripped:
        raise ValueError("custom_code step requires non-empty 'code'.")
    tree = ast.parse(stripped, mode="exec")
    _validate_ast(tree)
    compiled = compile(tree, "<pipeline_step>", "exec")
    namespace: dict[str, Any] = {
        "__builtins__": SAFE_BUILTINS,
        "df": frame.copy(),
        "pd": pd,
        "np": np,
    }
    exec(compiled, namespace, namespace)  # pylint: disable=exec-used
    candidate = (
        namespace["result"]
        if isinstance(namespace.get("result"), pd.DataFrame)
        else namespace.get("df")
    )
    if not isinstance(candidate, pd.DataFrame) or candidate.shape[1] < 1:
        raise RuntimeError(
            "Custom step must leave a non-empty DataFrame in `df` or `result`."
        )
    return candidate.copy()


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


def _execute_one_step(
    current: pd.DataFrame, idx: int, spec: dict[str, Any]
) -> tuple[pd.DataFrame, dict[str, Any] | None, dict[str, Any] | None]:
    """Run one built-in or custom_code step and return (next_df, step_rec, error)."""
    if not isinstance(spec, dict):
        raise ValueError(f"Unsupported pipeline operation: {spec!r}")
    op = spec.get("op")
    n_before, c_before = int(current.shape[0]), int(current.shape[1])

    if op == "custom_code":
        code_text = str(spec.get("code") or "").strip()
        title = str(spec.get("title") or f"自訂清理步驟 {idx - 1}")
        desc = str(spec.get("description") or "執行自訂 pandas 資料轉換。")
        try:
            next_df = _run_custom_step(current, code_text)
        except ValueError:
            raise
        except Exception as err:  # pylint: disable=broad-exception-caught
            return (
                current,
                None,
                {
                    "step_index": idx - 1,
                    "title": title,
                    "code": code_text,
                    "error": f"{type(err).__name__}: {err}",
                },
            )
        param_label = desc
    elif op in STEP_HANDLERS:
        default_desc, code_text = _builtin_step_meta(spec)
        next_df, default_title, param_label = STEP_HANDLERS[op](
            current, _numeric_columns(current), spec
        )
        title = str(spec.get("title") or default_title)
        desc = str(spec.get("description") or default_desc)
    else:
        raise ValueError(f"Unsupported pipeline operation: {spec!r}")

    rec = _step_record(
        f"{idx}. {title}", param_label, n_before, next_df, _numeric_columns(next_df)
    )
    _attach_step_meta(
        rec,
        title=title,
        description=desc,
        code=code_text,
        cols_before=c_before,
        cols_after=int(next_df.shape[1]),
    )
    return next_df, rec, None


def _run_flexible_pipeline(
    source: str | Path | IO[bytes] | IO[str],
    pipeline: list[dict[str, Any]],
) -> tuple[pd.DataFrame, dict[str, Any], dict[str, Any] | None]:
    """Execute a mixed built-in + custom_code pipeline with full step metadata."""
    frame = _load_csv(source)
    numeric_cols, _ = _validate_dataframe(frame, None)
    n_initial, c_initial = int(frame.shape[0]), int(frame.shape[1])

    first = _attach_step_meta(
        _step_record("1. Raw Input", "Validated CSV", n_initial, frame, numeric_cols),
        title="原始資料輸入",
        description="載入原始 CSV 資料並驗證基本格式。",
        code="# 原始 CSV 資料輸入",
        cols_before=c_initial,
        cols_after=c_initial,
    )
    steps: list[dict[str, Any]] = [first]
    current = frame.copy()
    step_error: dict[str, Any] | None = None

    for idx, spec in enumerate(pipeline, start=2):
        current, rec, step_error = _execute_one_step(current, idx, spec)
        if step_error is not None:
            break
        if rec is not None:
            steps.append(rec)

    final_num_cols = _numeric_columns(current)
    analysis = {
        "privacy_policy": {
            "raw_data_isolated": True,
            "ai_blind_mode": True,
            "raw_rows_exposed": 0,
        },
        "parameters": None,
        "pipeline": list(pipeline),
        "metadata": {
            "n_rows_before": n_initial,
            "n_rows_after": int(current.shape[0]),
            "total_rows_removed": n_initial - int(current.shape[0]),
            "n_cols": int(current.shape[1]),
            "raw_rows_exposed": 0,
            "columns": _build_column_metadata(current, final_num_cols),
        },
        "flowchart_steps": steps,
        "before_summary": steps[0]["step_summary"],
        "after_summary": _compute_numeric_summary(current, final_num_cols),
    }
    return current, analysis, step_error


def execute_data_command(
    source: str | Path | IO[bytes] | IO[str],
    pipeline: list[dict[str, Any]] | None = None,
    code: str | None = None,
    max_rows: int = 200,
) -> dict[str, Any]:
    """Run cleaning pipeline (including custom_code) and optional command for humans."""
    if pipeline is None:
        cleaned_df, analysis = run_pipeline_with_frame(source, pipeline=None)
        step_error = None
    else:
        cleaned_df, analysis, step_error = _run_flexible_pipeline(source, pipeline)

    cleaned_preview = _frame_to_table(cleaned_df, max_rows)
    execution = (
        _run_user_code(cleaned_df, code, max_rows)
        if code is not None and code.strip() and step_error is None
        else None
    )
    return {
        "human_only": True,
        "ai_blind_mode": True,
        "analysis": analysis,
        "cleaned_preview": cleaned_preview,
        "execution": execution,
        "step_error": step_error,
    }
