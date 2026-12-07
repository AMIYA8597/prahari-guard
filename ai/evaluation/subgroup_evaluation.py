"""Subgroup performance & customer-friction evaluation across personas and ticket buckets."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from ai.evaluation.metrics import compute_classification_metrics


def evaluate_subgroups(
    df: pd.DataFrame,
    y_true: np.ndarray,
    y_score: np.ndarray,
    *,
    group_col: str,
    threshold: float = 0.5,
) -> list[dict[str, Any]]:
    """Evaluate PR-AUC, FP/1k, and friction per subgroup without fabricating missing groups."""
    results: list[dict[str, Any]] = []
    if group_col not in df.columns:
        return results
    for grp, idx in df.groupby(group_col).groups.items():
        pos = np.asarray(list(idx), dtype=int)
        if len(pos) < 5:
            continue
        m = compute_classification_metrics(y_true[pos], y_score[pos], threshold=threshold)
        results.append({"subgroup": str(grp), **m})
    return results
