"""Cleaning steps for the synthetic hospital billing dataset.

Each step receives the DataFrame produced by the previous step and returns
the next one. The step bodies are the code of clean_data.pipeline.json, the
pipeline designed in the studio, unchanged. This file was converted from that
JSON by hand; a later change generates it from the JSON automatically.
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
import pandas as pd


def step_1(df: pd.DataFrame) -> pd.DataFrame:
    """Strip text values; values that become empty strings are missing."""
    text_cols = df.select_dtypes(include=["object", "string", "category"]).columns
    for col in text_cols:
        df[col] = (
            df[col]
            .astype("object")
            .map(lambda v: v.strip() if isinstance(v, str) else v)
        )
        df[col] = df[col].mask(df[col] == "", np.nan)
    return df


def step_2(df: pd.DataFrame) -> pd.DataFrame:
    """Drop rows identical in every column, keeping the first one."""
    df = df.drop_duplicates().copy()
    return df


def step_3(df: pd.DataFrame) -> pd.DataFrame:
    """Drop rows missing more than 3 values; keep rows missing 3 or fewer."""
    df = df[df.isna().sum(axis=1) <= 3].copy()
    return df


def step_4(df: pd.DataFrame) -> pd.DataFrame:
    """Drop rows whose age or billing_amount is negative; keep missing values."""
    for col in ["age", "billing_amount"]:
        values = pd.to_numeric(df[col], errors="coerce")
        df = df[~(values < 0)].copy()
    return df


# (title, description, function) in the order they run.
STEPS: tuple[tuple[str, str, Callable[[pd.DataFrame], pd.DataFrame]], ...] = (
    (
        "清除文字欄位前後空白",
        "去除所有文字欄位值的前後空白，變成空字串的值視為缺失值。",
        step_1,
    ),
    (
        "去除重複列",
        "移除所有欄位完全相同的重複資料，保留第一筆。",
        step_2,
    ),
    (
        "刪除缺失超過 3 個欄位的樣本",
        "一列中缺失欄位達 4 個以上時刪除，3 個以下保留。",
        step_3,
    ),
    (
        "移除年齡與帳單金額的負值",
        "刪除 age 或 billing_amount 小於 0 的列，缺失值保留。",
        step_4,
    ),
)
