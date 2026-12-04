import numpy as np
import pandas as pd


def clean_data(df: pd.DataFrame) -> pd.DataFrame:
    """End-to-end data cleaning pipeline (input: raw df -> output: cleaned df)."""
    df = df.copy()

    # Step 1: 清除文字欄位前後空白
    # 去除所有文字欄位值的前後空白，變成空字串的值視為缺失值。
    text_cols = df.select_dtypes(include=["object", "string", "category"]).columns
    for col in text_cols:
        df[col] = (
            df[col]
            .astype("object")
            .map(lambda v: v.strip() if isinstance(v, str) else v)
        )
        df[col] = df[col].mask(df[col] == "", np.nan)

    # Step 2: 去除重複列
    # 移除所有欄位完全相同的重複資料，保留第一筆。
    df = df.drop_duplicates().copy()

    # Step 3: 刪除缺失超過 3 個欄位的樣本
    # 一列中缺失欄位達 4 個以上時刪除，3 個以下保留。
    df = df[df.isna().sum(axis=1) <= 3].copy()

    # Step 4: 移除年齡與帳單金額的負值
    # 刪除 age 或 billing_amount 小於 0 的列，缺失值保留。
    for col in ["age", "billing_amount"]:
        values = pd.to_numeric(df[col], errors="coerce")
        df = df[~(values < 0)].copy()

    return df
