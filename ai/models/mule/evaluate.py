"""Mule account evaluation metrics including daily alert budget & typology breakdown."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from ai.evaluation.metrics import compute_classification_metrics
from ai.evaluation.subgroup_evaluation import evaluate_subgroups


def evaluate_mule_test_split(
    *,
    test_df: pd.DataFrame,
    y_test: np.ndarray,
    scores: np.ndarray,
    threshold: float,
) -> dict[str, Any]:
    """Compute account-level mule PR-AUC, recall@budget, hard-negative FPR, and typology recall."""
    hn = test_df["is_hard_negative"].to_numpy(dtype=bool) if "is_hard_negative" in test_df.columns else None
    metrics = compute_classification_metrics(
        y_test,
        scores,
        threshold=threshold,
        is_hard_negative=hn,
    )
    typology_breakdown = evaluate_subgroups(
        test_df.reset_index(drop=True),
        y_test,
        scores,
        group_col="mule_typology",
        threshold=threshold,
    )
    return {
        "metrics": metrics,
        "typology_breakdown": typology_breakdown,
    }
