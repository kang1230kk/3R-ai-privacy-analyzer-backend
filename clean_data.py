import numpy as np
import pandas as pd


def clean_data(df: pd.DataFrame) -> pd.DataFrame:
    """End-to-end data cleaning pipeline (input: raw df -> output: cleaned df)."""
    df = df.copy()

    # Step 1: Deduplication
    # 移除完全重複的資料列。
    df = df.drop_duplicates().copy()

    return df
