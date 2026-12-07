"""Platt / sigmoid probability calibration."""

from __future__ import annotations

import numpy as np
from sklearn.linear_model import LogisticRegression


def _to_logit(p: np.ndarray) -> np.ndarray:
    clipped = np.clip(np.asarray(p, dtype=float), 1e-6, 1.0 - 1e-6)
    return np.asarray(np.log(clipped / (1.0 - clipped)).reshape(-1, 1), dtype=float)


def fit_sigmoid_calibrator(raw_scores: np.ndarray, y_true: np.ndarray) -> LogisticRegression:
    """Fit 1D logistic calibration on logit-transformed raw model scores."""
    lr = LogisticRegression(C=1.0, solver="lbfgs")
    lr.fit(_to_logit(raw_scores), np.asarray(y_true, dtype=int))
    return lr


def apply_sigmoid(calibrator: LogisticRegression, raw_scores: np.ndarray) -> np.ndarray:
    """Apply fitted Platt/sigmoid calibrator returning calibrated probabilities."""
    probs = calibrator.predict_proba(_to_logit(raw_scores))[:, 1]
    return np.clip(np.asarray(probs, dtype=float), 0.0, 1.0)
