"""Operational threshold selection strictly on validation/calibration data (never test set)."""

from __future__ import annotations

import numpy as np

from ai.schemas.model_schema import ThresholdProfile

_UNATTAINABLE = "; cap NOT attainable: the top tied score group alone exceeds it (threshold is 1.0)"


def lowest_threshold_with_at_most(scores: np.ndarray, max_count: int) -> float:
    """Lowest threshold ``t`` such that ``count(scores >= t) <= max_count``, respecting ties.

    A quantile threshold ignores ties: with step-shaped (e.g. isotonic-calibrated) scores, every
    row tied at the quantile value is alerted and the budget is silently exceeded. Here a tied
    group is either admitted whole or not at all. If even the top group exceeds the cap, the
    threshold is placed just above the maximum score (no alerts).
    """
    ys = np.asarray(scores, dtype=float)
    if len(ys) == 0:
        return 1.0
    uniq = np.unique(ys)[::-1]  # descending
    counts = np.searchsorted(np.sort(ys), uniq, side="left")  # rows strictly below each value
    alerted = len(ys) - counts  # rows >= each value
    ok = uniq[alerted <= max(int(max_count), 0)]
    if len(ok) == 0:
        return float(min(np.nextafter(uniq[0], np.inf), 1.0))
    return float(ok.min())


def select_threshold_profiles(
    y_val: np.ndarray,
    scores_val: np.ndarray,
    *,
    alert_budget_frac: float = 0.02,
    max_fp_per_1k: float = 5.0,
) -> list[ThresholdProfile]:
    """Select auditable threshold profiles from validation predictions.

    Thresholds are kept at full precision (rounding could move a tied group across the cut) and
    every profile is applied as ``score >= threshold``.
    """
    yt = np.asarray(y_val, dtype=int)
    ys = np.clip(np.asarray(scores_val, dtype=float), 0.0, 1.0)
    n_legit = int(np.sum(yt == 0))

    # 1. Alert budget: at most floor(alert_budget_frac * n) validation rows alerted (ties respected).
    budget_rows = int(np.floor(alert_budget_frac * len(ys)))
    t_budget = lowest_threshold_with_at_most(ys, budget_rows) if len(ys) > 0 else 0.5
    budget_hits = int(np.sum(ys >= t_budget))

    # 2. Low false-positive tolerance: at most floor(max_fp_per_1k / 1000 * n_legit) legit alerts.
    fp_cap = int(np.floor(max_fp_per_1k / 1000.0 * n_legit))
    if n_legit > 0:
        legit = ys[yt == 0]
        cands = np.unique(np.concatenate([ys, [min(float(np.nextafter(legit.max(), np.inf)), 1.0)]]))
        fp_at = np.array([int(np.sum(legit >= t)) for t in cands])
        t_low_fp = float(cands[fp_at <= fp_cap].min()) if np.any(fp_at <= fp_cap) else 1.0
    else:
        t_low_fp = 0.65
    low_fp_hits = int(np.sum(ys[yt == 0] >= t_low_fp)) if n_legit > 0 else 0

    # 3. Validation F1-maximizing threshold over every distinct score (ties evaluated as groups).
    grid = np.unique(ys) if len(ys) > 0 else np.asarray([0.5])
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
            threshold=float(np.clip(best_t, 0.0, 1.0)),
            rationale=f"Validation F1-optimal threshold (val F1={best_f1:.3f})",
        ),
        ThresholdProfile(
            profile_name="alert_budget",
            threshold=float(np.clip(t_budget, 0.0, 1.0)),
            rationale=(
                f"Top {alert_budget_frac * 100:.1f}% review capacity on validation: "
                f"{budget_hits} of {len(ys)} rows alerted (cap {budget_rows}, ties kept whole)"
                + (_UNATTAINABLE if budget_hits > budget_rows else "")
            ),
            alert_budget=alert_budget_frac,
        ),
        ThresholdProfile(
            profile_name="low_fp_tolerance",
            threshold=float(np.clip(t_low_fp, 0.0, 1.0)),
            rationale=(
                f"Targeted <= {max_fp_per_1k:.1f} false positives per 1,000 legitimate validation rows: "
                f"{low_fp_hits} FP of {n_legit} legit (cap {fp_cap})"
                + (_UNATTAINABLE if low_fp_hits > fp_cap else "")
            ),
            expected_fp_per_1k=max_fp_per_1k,
        ),
    ]
