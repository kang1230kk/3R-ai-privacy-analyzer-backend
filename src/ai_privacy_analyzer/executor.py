"""Restricted AST-validated pandas executor for human-facing outputs."""

from __future__ import annotations

import ast
import builtins
import contextlib
import io
import math
from pathlib import Path
from typing import IO, Any

import numpy as np
import pandas as pd

from ai_privacy_analyzer.ai_privacy_analyzer import run_pipeline_with_frame

SAFE_BUILTINS: dict[str, Any] = {
    "abs": abs,
    "all": all,
    "any": any,
    "bool": bool,
    "dict": dict,
    "enumerate": enumerate,
    "float": float,
    "int": int,
    "len": len,
    "list": list,
    "max": max,
    "min": min,
    "print": builtins.print,
    "range": range,
    "round": round,
    "set": set,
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


def _validate_ast(tree: ast.AST) -> None:
    """Reject imports, private/dunder attributes, and dangerous builtin calls."""
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom, ast.Global, ast.Nonlocal)):
            raise ValueError(
                f"Disallowed operation in data command: {type(node).__name__}"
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
    value: Any, stdout_text: str, code: str, max_rows: int
) -> dict[str, Any]:
    """Convert Python execution output into a structured response payload."""
    base: dict[str, Any] = {
        "ok": True,
        "code": code,
        "stdout": stdout_text,
        "result_type": "none",
        "columns": [],
        "rows": [],
        "shape": None,
        "text": "",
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
    elif value is not None:
        base.update({"result_type": "text", "text": str(value)})
    return base


def _run_user_code(
    cleaned_df: pd.DataFrame, code: str, max_rows: int
) -> dict[str, Any]:
    """Parse, validate, and execute restricted pandas code against cleaned_df."""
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
    namespace: dict[str, Any] = {
        "__builtins__": SAFE_BUILTINS,
        "df": cleaned_df.copy(),
        "pd": pd,
        "np": np,
    }
    stdout_buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(stdout_buf):
            exec(compiled, namespace, namespace)  # pylint: disable=exec-used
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
            "error": f"{type(error).__name__}: {error}",
        }

    value = (
        namespace["result"] if "result" in namespace else namespace.get("_last_expr")
    )
    return _format_execution_result(
        value, stdout_buf.getvalue().strip(), stripped, max_rows
    )


def execute_data_command(
    source: str | Path | IO[bytes] | IO[str],
    pipeline: list[dict[str, Any]] | None = None,
    code: str | None = None,
    max_rows: int = 200,
) -> dict[str, Any]:
    """Run cleaning pipeline and optional restricted pandas command for human review."""
    cleaned_df, analysis = run_pipeline_with_frame(source, pipeline=pipeline)
    cleaned_preview = _frame_to_table(cleaned_df, max_rows)
    execution = (
        _run_user_code(cleaned_df, code, max_rows)
        if code is not None and code.strip()
        else None
    )
    return {
        "human_only": True,
        "ai_blind_mode": True,
        "analysis": analysis,
        "cleaned_preview": cleaned_preview,
        "execution": execution,
    }
