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


def test_execute_custom_code_pipeline_and_repr_builtin():
    """custom_code steps can freely drop columns, filter rows, and use repr()."""
    csv_wide = (
        b"dept,val,mostly_na\n"
        b" A ,10,\n"
        b" A ,20,\n"
        b" B ,30,\n"
        b" B ,40,\n"
        b" C ,50,\n"
    )
    res = execute_data_command(
        io.BytesIO(csv_wide),
        pipeline=[
            {
                "op": "custom_code",
                "title": "刪除缺失超過 8 成的變數",
                "description": "移除 NA 比例高於 80% 的欄位。",
                "code": "df = df.loc[:, df.isna().mean() <= 0.8]",
            },
            {
                "op": "trim_whitespace",
                "title": "清除文字空白",
                "description": "去掉前後空白。",
            },
        ],
        code="result = [repr(c) for c in df.columns]",
    )
    assert res["step_error"] is None
    assert res["cleaned_preview"]["columns"] == ["dept", "val"]
    steps = res["analysis"]["flowchart_steps"]
    assert len(steps) == 3
    assert steps[1]["cols_before"] == 3 and steps[1]["cols_after"] == 2
    assert steps[1]["description"] == "移除 NA 比例高於 80% 的欄位。"
    assert "df.isna().mean()" in steps[1]["code"]
    assert res["execution"]["ok"] is True
    assert "'dept'" in res["execution"]["text"]

    res_err = execute_data_command(
        io.BytesIO(csv_wide),
        pipeline=[
            {
                "op": "custom_code",
                "title": "壞步驟",
                "description": "測試錯誤回報",
                "code": "df = df.drop(columns=['not_found'])",
            }
        ],
    )
    assert res_err["step_error"] is not None
    assert "KeyError" in res_err["step_error"]["error"]


def test_execute_captures_matplotlib_and_seaborn_images():
    """Plotting commands using plt/sns/pandas capture base64 PNG charts cleanly."""
    csv_num = b"x,y,grp\n1,2,a\n2,4,a\n3,6,b\n4,8,b\n5,10,b\n"
    res_pair = execute_data_command(
        io.BytesIO(csv_num),
        pipeline=[],
        code="sns.pairplot(df[['x', 'y']])",
    )
    ex1 = res_pair["execution"]
    assert ex1["ok"] is True
    assert ex1["result_type"] == "image"
    assert len(ex1["images"]) == 1
    assert len(ex1["images"][0]) > 500

    res_scatter = execute_data_command(
        io.BytesIO(csv_num),
        pipeline=[],
        code="pd.plotting.scatter_matrix(df[['x', 'y']]); plt.show()",
    )
    ex2 = res_scatter["execution"]
    assert ex2["ok"] is True
    assert ex2["result_type"] == "image"
    assert len(ex2["images"]) == 1

    res_combo = execute_data_command(
        io.BytesIO(csv_num),
        pipeline=[],
        code="plt.figure(); plt.hist(df['x']); result = df[['x', 'y']].describe()",
    )
    ex3 = res_combo["execution"]
    assert ex3["ok"] is True
    assert ex3["result_type"] == "table"
    assert len(ex3["images"]) == 1


def test_execute_allows_whitelisted_data_imports_and_blocks_others():
    """Allowlisted data/stats imports work while network/os imports stay blocked."""
    csv_num = b"x,y,grp\n1,2,a1\n2,4,a2\n3,6,b3\n4,8,b4\n5,10,b5\n"
    res = execute_data_command(
        io.BytesIO(csv_num),
        pipeline=[
            {
                "op": "custom_code",
                "title": "正規化與文字清理",
                "description": "使用 re 與 sklearn StandardScaler 清理並標準化欄位。",
                "code": (
                    "import re\n"
                    "from sklearn.preprocessing import StandardScaler\n"
                    "df['grp'] = df['grp'].map(lambda s: re.sub(r'\\d+', '', str(s)))\n"
                    "df['x_z'] = StandardScaler().fit_transform(df[['x']]).ravel()\n"
                ),
            }
        ],
        code=(
            "from scipy import stats\n"
            "r, _ = stats.pearsonr(df['x'], df['y'])\n"
            "result = round(float(r), 4)\n"
        ),
    )
    assert res["step_error"] is None
    assert res["cleaned_preview"]["rows"][0]["grp"] == "a"
    assert "x_z" in res["cleaned_preview"]["columns"]
    assert res["execution"]["ok"] is True
    assert res["execution"]["text"] == "1.0"

    for bad_import in [
        "import requests",
        "import subprocess",
        "from urllib import request",
        "import socket",
        "from os import path",
        "from math import *",
    ]:
        with pytest.raises(ValueError, match="Disallowed"):
            execute_data_command(io.BytesIO(csv_num), pipeline=[], code=bad_import)
