"""Unit tests for generating package code from a pipeline spec."""

import black
import numpy as np
import pandas as pd
import pytest

from ai_privacy_analyzer.ai_privacy_analyzer import (
    STEP_CATALOG,
    STEP_HANDLERS,
    _numeric_columns,
)
from ai_privacy_analyzer.executor import _run_custom_step
from ai_privacy_analyzer.render import render_dataset, render_pipeline_steps

FRAME = pd.DataFrame(
    {
        "dept": [" A ", "A", "B", "B", "C", None],
        "val": [10.0, 10.0, -5.0, 20.0, 1000.0, np.nan],
        "n": [1, 1, 2, 3, 4, 5],
    }
)

DATASET = {
    "required_columns": ["dept", "val", "n"],
    "numeric_columns": ["val", "n"],
    "group_column": "dept",
    "value_column": "val",
}


def _load_steps(source):
    """Execute generated source and return its STEPS."""
    namespace = {}
    exec(compile(source, "<generated>", "exec"), namespace)  # pylint: disable=exec-used
    return namespace["STEPS"]


def _run(source, frame):
    for _, _, func in _load_steps(source):
        frame = func(frame.copy())
    return frame


def test_custom_code_without_result_returns_df():
    """A custom step that changes df returns df, like the studio does."""
    code = "df = df[df['val'] > 0]"
    source = render_pipeline_steps([{"op": "custom_code", "code": code}])

    assert "return df" in source
    expected = _run_custom_step(FRAME.copy(), code)
    pd.testing.assert_frame_equal(_run(source, FRAME), expected)


def test_custom_code_with_result_returns_result():
    """A custom step that sets result returns result, like the studio does."""
    code = "result = df[['dept', 'val']].dropna()"
    source = render_pipeline_steps([{"op": "custom_code", "code": code}])

    assert "result = None" in source
    expected = _run_custom_step(FRAME.copy(), code)
    pd.testing.assert_frame_equal(_run(source, FRAME), expected)


def test_imports_move_to_the_top_of_the_module():
    """Imports inside step code are moved to the module top."""
    code = (
        "import re\n"
        "df['dept'] = df['dept'].map("
        "lambda v: re.sub(' ', '', v) if isinstance(v, str) else v)"
    )
    source = render_pipeline_steps([{"op": "custom_code", "code": code}])

    assert "\nimport re\n" in source
    assert "    import re" not in source
    result = _run(source, FRAME)
    assert result["dept"].tolist()[:2] == ["A", "A"]


def test_numpy_is_imported_only_when_used():
    """import numpy appears only when a step uses np."""
    without_np = render_pipeline_steps([{"op": "drop_duplicates"}])
    with_np = render_pipeline_steps(
        [{"op": "custom_code", "code": "df = df.replace(-5.0, np.nan)"}]
    )
    assert "import numpy" not in without_np
    assert "import numpy as np" in with_np


@pytest.mark.parametrize(
    "code",
    ["import os", "open('x')", "df.__class__", "global df"],
)
def test_disallowed_code_is_rejected(code):
    """Code the studio refuses to run is refused by the generator too."""
    with pytest.raises(ValueError, match="Disallowed"):
        render_pipeline_steps([{"op": "custom_code", "code": code}])


@pytest.mark.parametrize(
    "spec",
    [
        {"op": "trim_whitespace"},
        {"op": "drop_duplicates"},
        {"op": "drop_missing_rows", "max_missing_ratio": 0.3},
        {"op": "drop_negative", "target": "val"},
        {"op": "drop_negative"},
        {"op": "filter_outliers_iqr", "iqr_multiplier": 1.5, "target": "val"},
        {"op": "filter_range", "min_value": 0, "max_value": 100, "target": "val"},
        {"op": "filter_range", "min_value": 0, "target": "val"},
    ],
)
def test_builtin_steps_match_the_studio(spec):
    """Generated code for each built-in step cleans exactly like the studio."""
    source = render_pipeline_steps([spec])
    expected, _, _ = STEP_HANDLERS[spec["op"]](
        FRAME.copy(), _numeric_columns(FRAME), spec
    )
    pd.testing.assert_frame_equal(_run(source, FRAME), expected)


def test_every_builtin_operation_is_covered():
    """The test above covers every operation in the studio's catalog."""
    assert {item["op"] for item in STEP_CATALOG} == set(STEP_HANDLERS)


def test_generated_code_is_already_formatted():
    """Generated code passes black unchanged, and STEPS keeps titles in order."""
    source = render_pipeline_steps(
        [
            {"op": "drop_duplicates", "title": "去重", "description": "說明" * 50},
            {"op": "custom_code", "code": "df = df.dropna()"},
        ]
    )
    assert black.format_str(source, mode=black.Mode()) == source
    assert all(len(line) <= 88 for line in source.splitlines())
    titles = [title for title, _, _ in _load_steps(source)]
    assert titles == ["去重", "自訂清理步驟 2"]


@pytest.mark.parametrize(
    "description",
    [
        '請刪除 "x"',
        '"',
        'a """ b',
        'ends with """',
        "ends with a backslash \\",
        '"quoted" ' * 20 + "\\" * 30 + '"',
    ],
)
def test_quotes_and_backslashes_in_descriptions_are_escaped(description):
    """Descriptions with quotes or backslashes still give valid, formatted code."""
    source = render_pipeline_steps(
        [{"op": "drop_duplicates", "description": description}]
    )
    assert black.format_str(source, mode=black.Mode()) == source
    [(_, text, func)] = _load_steps(source)
    assert text == description
    assert " ".join(func.__doc__.split()) == " ".join(description.split())


@pytest.mark.parametrize(
    ("pipeline", "match_text"),
    [
        ({"op": "drop_duplicates"}, "must be a list"),
        ([{"op": "eval_hack"}], "unsupported operation"),
        ([{"op": "custom_code", "code": "  "}], "has no code"),
        (["drop_duplicates"], "must be an object"),
        ([{"op": "custom_code", "code": "df = ("}], "not valid Python"),
    ],
)
def test_invalid_pipelines_are_rejected(pipeline, match_text):
    """Malformed pipelines raise ValueError with a clear message."""
    with pytest.raises(ValueError, match=match_text):
        render_pipeline_steps(pipeline)


def test_render_dataset_writes_the_contract():
    """dataset.py lists text and numeric columns in the CSV's order."""
    source = render_dataset(DATASET)
    namespace = {}
    exec(compile(source, "<dataset>", "exec"), namespace)  # pylint: disable=exec-used
    assert namespace["get_dataset_contract"]() == {
        "required_columns": ["dept", "val", "n"],
        "text_columns": ["dept"],
        "numeric_columns": ["val", "n"],
        "group_column": "dept",
        "value_column": "val",
    }


@pytest.mark.parametrize(
    ("change", "match_text"),
    [
        ({"required_columns": []}, "non-empty list"),
        ({"required_columns": ["dept", "dept"]}, "duplicate"),
        ({"numeric_columns": ["other"]}, "numeric_columns"),
        ({"group_column": "other"}, "group_column"),
        ({"value_column": "dept"}, "value_column"),
    ],
)
def test_render_dataset_rejects_inconsistent_contracts(change, match_text):
    """A contract that does not hang together raises ValueError."""
    with pytest.raises(ValueError, match=match_text):
        render_dataset({**DATASET, **change})
