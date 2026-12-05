"""Input contract for the synthetic hospital billing dataset.

The cleaning pipeline expects exactly these columns, in any order. The
dataset itself is data/messy_hospital_billing.csv: synthetic (fake) records
that imitate a hospital billing export, including deliberate dirty values.
"""

from __future__ import annotations

from typing import Any

TEXT_COLUMNS: tuple[str, ...] = ("department", "region")
NUMERIC_COLUMNS: tuple[str, ...] = ("age", "bmi", "stay_days", "billing_amount")
REQUIRED_COLUMNS: tuple[str, ...] = TEXT_COLUMNS + NUMERIC_COLUMNS

# The result table groups the cleaned rows by this column and summarises
# the value column for each group.
GROUP_COLUMN = "department"
VALUE_COLUMN = "billing_amount"


def get_dataset_contract() -> dict[str, Any]:
    """Return the expected input columns and the summary grouping."""
    return {
        "required_columns": list(REQUIRED_COLUMNS),
        "text_columns": list(TEXT_COLUMNS),
        "numeric_columns": list(NUMERIC_COLUMNS),
        "group_column": GROUP_COLUMN,
        "value_column": VALUE_COLUMN,
    }
