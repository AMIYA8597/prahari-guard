"""Payer model evaluation & subgroup reporting on untouched temporal test split."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from ai.calibration.evaluation import reliability_curve_bins
from ai.evaluation.cost_analysis import compute_cost_weighted_summary
from ai.evaluation.metrics import compute_classification_metrics
from ai.evaluation.subgroup_evaluation import evaluate_subgroups


def evaluate_payer_test_split(
    *,
    test_df: pd.DataFrame,
    y_test: np.ndarray,
    scores: np.ndarray,
    threshold: float,
) -> dict[str, Any]:
    """Compute full payer test metrics, reliability curve, cost summary, and persona subgroups."""
    amounts = test_df["amount_paise"].to_numpy(dtype=np.int64)
    hn = test_df["is_hard_negative"].to_numpy(dtype=bool)
    metrics = compute_classification_metrics(
        y_test,
        scores,
        threshold=threshold,
        amounts_paise=amounts,
        is_hard_negative=hn,
    )
    cost = compute_cost_weighted_summary(y_test, scores, amounts, threshold=threshold)
    reliability = reliability_curve_bins(y_test, scores, n_bins=10)
    persona_subgroups = evaluate_subgroups(
        test_df.reset_index(drop=True),
        y_test,
        scores,
        group_col="persona",
        threshold=threshold,
    )
    return {
        "metrics": metrics,
        "cost_summary": cost,
        "reliability_bins": reliability,
        "persona_subgroups": persona_subgroups,
    }
