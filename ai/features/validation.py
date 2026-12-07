"""Feature validation, NaN/inf guards, and training-serving schema checks."""

from __future__ import annotations

import numpy as np
import pandas as pd

from ai.features.registry import FEATURE_REGISTRY


def validate_feature_frame(
    df: pd.DataFrame,
    expected_columns: tuple[str, ...],
    *,
    allow_null_columns: tuple[str, ...] = (),
) -> list[str]:
    """Validate required feature columns, registry membership, and finite numeric values."""
    errors: list[str] = []
    for col in expected_columns:
        if col not in df.columns:
            errors.append(f"Missing feature column: {col}")
            continue
        if col not in FEATURE_REGISTRY:
            errors.append(f"Unregistered feature column: {col}")
        series = df[col]
        if pd.api.types.is_numeric_dtype(series):
            vals = series.to_numpy(dtype=float, na_value=0.0)
            if not np.all(np.isfinite(vals)):
                errors.append(f"Non-finite values in column: {col}")
        if col not in allow_null_columns and series.isna().any():
            errors.append(f"Unexpected nulls in column: {col}")
    return errors
