"""Reliability diagram bins and Expected Calibration Error (ECE)."""

from __future__ import annotations

from typing import Any

import numpy as np


def reliability_curve_bins(
    y_true: np.ndarray,
    y_prob: np.ndarray,
    *,
    n_bins: int = 10,
) -> list[dict[str, Any]]:
    """Compute binned empirical frequencies vs mean predicted probabilities."""
    yt = np.asarray(y_true, dtype=float)
    yp = np.clip(np.asarray(y_prob, dtype=float), 0.0, 1.0)
    edges = np.linspace(0.0, 1.0, n_bins + 1)
    bins: list[dict[str, Any]] = []
    for i in range(n_bins):
        lo, hi = float(edges[i]), float(edges[i + 1])
        mask = (yp >= lo) & (yp <= hi) if i == n_bins - 1 else (yp >= lo) & (yp < hi)
        cnt = int(np.sum(mask))
        bins.append(
            {
                "bin_low": lo,
                "bin_high": hi,
                "count": cnt,
                "mean_pred": float(np.mean(yp[mask])) if cnt > 0 else 0.0,
                "empirical_pos_rate": float(np.mean(yt[mask])) if cnt > 0 else 0.0,
            }
        )
    return bins


def expected_calibration_error(
    y_true: np.ndarray,
    y_prob: np.ndarray,
    *,
    n_bins: int = 10,
) -> float:
    """Compute ECE across uniform probability bins."""
    n = len(y_true)
    if n == 0:
        return 0.0
    bins = reliability_curve_bins(y_true, y_prob, n_bins=n_bins)
    ece = 0.0
    for b in bins:
        if b["count"] > 0:
            ece += (b["count"] / n) * abs(b["empirical_pos_rate"] - b["mean_pred"])
    return float(ece)
