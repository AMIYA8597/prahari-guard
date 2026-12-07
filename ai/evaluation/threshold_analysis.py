"""Operational threshold selection strictly on validation/calibration data (never test set)."""

from __future__ import annotations

import numpy as np

from ai.schemas.model_schema import ThresholdProfile


def select_threshold_profiles(
    y_val: np.ndarray,
    scores_val: np.ndarray,
    *,
    alert_budget_frac: float = 0.02,
    max_fp_per_1k: float = 5.0,
) -> list[ThresholdProfile]:
    """Select auditable threshold profiles from validation predictions."""
    yt = np.asarray(y_val, dtype=int)
    ys = np.clip(np.asarray(scores_val, dtype=float), 0.0, 1.0)
    legit_scores = ys[yt == 0]

    # 1. Alert budget threshold (top alert_budget_frac of validation traffic)
    q_budget = float(np.quantile(ys, 1.0 - alert_budget_frac)) if len(ys) > 0 else 0.5
    # 2. Low false-positive tolerance threshold (<= max_fp_per_1k on legit)
    if len(legit_scores) > 0:
        fp_frac = min(max(max_fp_per_1k / 1000.0, 0.0001), 0.5)
        q_low_fp = float(np.quantile(legit_scores, 1.0 - fp_frac))
    else:
        q_low_fp = 0.65

    # 3. Validation F1-maximizing threshold across quantile grid
    grid = np.unique(np.quantile(ys, np.linspace(0.5, 0.995, 40))) if len(ys) > 0 else [0.5]
    best_t = 0.5
    best_f1 = -1.0
    for t in grid:
        preds = (ys >= t).astype(int)
        tp = int(np.sum((yt == 1) & (preds == 1)))
        fp = int(np.sum((yt == 0) & (preds == 1)))
        fn = int(np.sum((yt == 1) & (preds == 0)))
        f1 = (2.0 * tp) / max(2 * tp + fp + fn, 1)
        if f1 > best_f1:
            best_f1 = f1
            best_t = float(t)

    return [
        ThresholdProfile(
            profile_name="research_f1_opt",
            threshold=round(float(np.clip(best_t, 0.01, 0.99)), 4),
            rationale=f"Validation F1-optimal threshold (val F1={best_f1:.3f})",
        ),
        ThresholdProfile(
            profile_name="alert_budget",
            threshold=round(float(np.clip(q_budget, 0.01, 0.99)), 4),
            rationale=f"Top {alert_budget_frac * 100:.1f}% review capacity budget on validation split",
            alert_budget=alert_budget_frac,
        ),
        ThresholdProfile(
            profile_name="low_fp_tolerance",
            threshold=round(float(np.clip(q_low_fp, 0.01, 0.99)), 4),
            rationale=f"Targeted <= {max_fp_per_1k:.1f} false positives per 1,000 legitimate transactions",
            expected_fp_per_1k=max_fp_per_1k,
        ),
    ]
