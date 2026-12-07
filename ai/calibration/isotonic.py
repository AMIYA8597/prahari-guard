"""Isotonic regression probability calibration."""

from __future__ import annotations

import numpy as np
from sklearn.isotonic import IsotonicRegression


def fit_isotonic_calibrator(raw_scores: np.ndarray, y_true: np.ndarray) -> IsotonicRegression:
    """Fit out-of-bounds-clipped IsotonicRegression calibrator."""
    iso = IsotonicRegression(y_min=0.0, y_max=1.0, out_of_bounds="clip")
    iso.fit(np.asarray(raw_scores, dtype=float), np.asarray(y_true, dtype=int))
    return iso


def apply_isotonic(calibrator: IsotonicRegression, raw_scores: np.ndarray) -> np.ndarray:
    """Apply fitted isotonic calibrator to raw scores."""
    preds = calibrator.predict(np.asarray(raw_scores, dtype=float))
    return np.clip(np.asarray(preds, dtype=float), 0.0, 1.0)
