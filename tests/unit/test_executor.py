"""Unit tests for the AST-restricted isolated data-command executor."""

import io

import pytest

from ai_privacy_analyzer.executor import execute_data_command

SAMPLE_CSV = (
    b"dept,val,note\n"
    b" A ,10,ok\n"
    b" A ,10,ok\n"
    b" B ,20,\n"
    b" B ,-5,neg\n"
    b" C ,30,hi\n"
)


def test_execute_preview_and_pipeline_steps():
    """execute_data_command applies pipeline steps and returns JSON-safe preview."""
    res = execute_data_command(
        io.BytesIO(SAMPLE_CSV),
        pipeline=[
            {"op": "trim_whitespace"},
            {"op": "drop_duplicates"},
            {"op": "drop_negative", "target": "val"},
        ],
    )
    assert res["human_only"] is True
    assert res["ai_blind_mode"] is True
    assert res["execution"] is None
    assert res["analysis"]["metadata"]["raw_rows_exposed"] == 0
    assert res["cleaned_preview"]["columns"] == ["dept", "val", "note"]
    assert res["cleaned_preview"]["total_rows"] == 3
    assert res["cleaned_preview"]["rows"][0] == {"dept": "A", "val": 10, "note": "ok"}
    assert res["cleaned_preview"]["rows"][1]["note"] is None


def test_execute_expression_series_and_stdout():
    """execute_data_command supports expressions, Series->table, and stdout."""
    res_df = execute_data_command(
        io.BytesIO(SAMPLE_CSV),
        pipeline=[],
        code="print('checking')\ndf.head(2)",
    )
    ex1 = res_df["execution"]
    assert ex1["ok"] is True
    assert ex1["stdout"] == "checking"
    assert ex1["result_type"] == "table"
    assert ex1["shape"] == [2, 3]

    res_series = execute_data_command(
        io.BytesIO(SAMPLE_CSV),
        pipeline=[],
        code="result = df.isna().sum()",
    )
    ex2 = res_series["execution"]
    assert ex2["ok"] is True
    assert ex2["result_type"] == "table"
    assert len(ex2["rows"]) == 3


def test_execute_rejects_unsafe_ast_operations():
    """Imports, dunder attributes, and unsafe builtins raise ValueError."""
    for bad_code in [
        "import os",
        "from sys import exit",
        "open('/etc/passwd')",
        "df.__class__",
        "eval('1+1')",
    ]:
        with pytest.raises(ValueError, match="Disallowed"):
            execute_data_command(io.BytesIO(SAMPLE_CSV), pipeline=[], code=bad_code)


def test_execute_handles_syntax_and_runtime_errors():
    """Syntax and runtime errors return ok=False cleanly without crashing."""
    bad_syntax = execute_data_command(io.BytesIO(SAMPLE_CSV), pipeline=[], code="df[")
    assert bad_syntax["execution"]["ok"] is False
    assert "SyntaxError" in bad_syntax["execution"]["error"]

    bad_col = execute_data_command(
        io.BytesIO(SAMPLE_CSV), pipeline=[], code="df['missing_col']"
    )
    assert bad_col["execution"]["ok"] is False
    assert "KeyError" in bad_col["execution"]["error"]
