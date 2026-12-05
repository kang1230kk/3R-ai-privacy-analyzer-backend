"""Unit tests for each cleaning step in pipeline_steps.py."""

import math

import numpy as np
import pandas as pd

from ai_privacy_analyzer.pipeline_steps import STEPS, step_1, step_2, step_3, step_4


def _frame(rows):
    columns = ["department", "region", "age", "bmi", "stay_days", "billing_amount"]
    return pd.DataFrame(rows, columns=columns)


def test_steps_run_in_declared_order():
    """STEPS lists the four steps in the order the pipeline runs them."""
    assert [func for _, _, func in STEPS] == [step_1, step_2, step_3, step_4]
    assert all(title and description for title, description, _ in STEPS)


def test_step_1_strips_text_and_turns_blank_text_into_missing():
    """Text values lose outer spaces; blank text becomes missing; numbers stay."""
    frame = _frame(
        [
            ["  Cardiology ", " East", 30, 22.5, 3, 100.0],
            ["Oncology", "   ", 40, 25.0, 4, 200.0],
        ]
    )
    result = step_1(frame)
    assert result["department"].tolist() == ["Cardiology", "Oncology"]
    assert result["region"].iloc[0] == "East"
    assert pd.isna(result["region"].iloc[1])
    assert result["age"].tolist() == [30, 40]
    assert result["billing_amount"].tolist() == [100.0, 200.0]


def test_step_2_keeps_the_first_of_identical_rows():
    """Rows equal in every column are dropped except the first."""
    frame = _frame(
        [
            ["A", "N", 30, 22.5, 3, 100.0],
            ["A", "N", 30, 22.5, 3, 100.0],
            ["A", "N", 31, 22.5, 3, 100.0],
        ]
    )
    result = step_2(frame)
    assert result.index.tolist() == [0, 2]


def test_step_3_keeps_three_missing_and_drops_four():
    """The boundary is inclusive: 3 missing values stay, 4 are dropped."""
    frame = _frame(
        [
            ["A", None, None, None, 3, 100.0],
            ["A", None, None, None, None, 100.0],
            ["A", "N", 30, 22.5, 3, 100.0],
        ]
    )
    result = step_3(frame)
    assert result.index.tolist() == [0, 2]


def test_step_4_drops_negatives_and_keeps_missing_and_zero():
    """Negative age or billing is dropped; missing and zero values are kept."""
    frame = _frame(
        [
            ["A", "N", -4, 22.5, 3, 100.0],
            ["B", "N", 30, 22.5, 3, -50.0],
            ["C", "N", np.nan, 22.5, 3, 100.0],
            ["D", "N", 30, 22.5, 3, np.nan],
            ["E", "N", 0, 22.5, 3, 0.0],
        ]
    )
    result = step_4(frame)
    assert result["department"].tolist() == ["C", "D", "E"]
    assert math.isnan(result.loc[2, "age"])
    assert math.isnan(result.loc[3, "billing_amount"])
