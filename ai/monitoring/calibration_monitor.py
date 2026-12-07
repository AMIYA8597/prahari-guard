"""Calibration health monitoring across delayed-label fraud outcomes."""

from __future__ import annotations

from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field
from sklearn.metrics import brier_score_loss

from ai.calibration.evaluation import expected_calibration_error


class CalibrationMonitorReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["NORMAL", "WATCH", "DEGRADED", "CRITICAL", "LABELS_UNAVAILABLE"]
    labeled_count: int = Field(ge=0)
    brier_score: float | None = None
    ece: float | None = None
    mean_pred_prob: float | None = None
    empirical_positive_rate: float | None = None
    calibration_gap: float | None = None
    message: str


def evaluate_calibration_health(
    y_true: np.ndarray | None,
    y_prob: np.ndarray | None,
    *,
    watch_ece: float = 0.05,
    degraded_ece: float = 0.08,
    critical_ece: float = 0.12,
    min_labeled_rows: int = 30,
) -> CalibrationMonitorReport:
    """Measure Brier score & ECE when sufficient confirmed fraud labels exist."""
    if y_true is None or y_prob is None:
        return CalibrationMonitorReport(
            status="LABELS_UNAVAILABLE",
            labeled_count=0,
            message="Confirmed outcome labels are delayed or unavailable; skipping calibration drift check.",
        )

    yt_arr = np.asarray(y_true, dtype=float)
    yp_arr = np.asarray(y_prob, dtype=float)
    valid = np.isfinite(yt_arr) & np.isfinite(yp_arr)
    yt = yt_arr[valid].astype(int)
    yp = np.clip(yp_arr[valid], 0.0, 1.0)

    if len(yt) < min_labeled_rows or len(np.unique(yt)) < 2:
        return CalibrationMonitorReport(
            status="LABELS_UNAVAILABLE",
            labeled_count=len(yt),
            message=(
                f"Insufficient matured labeled rows ({len(yt)} < {min_labeled_rows} or single class); "
                "calibration drift cannot be evaluated reliably yet."
            ),
        )

    ece_val = float(expected_calibration_error(yt, yp, n_bins=10))
    brier_val = float(brier_score_loss(yt, yp))
    mean_p = float(np.mean(yp))
    emp_pos = float(np.mean(yt))
    gap = abs(mean_p - emp_pos)

    status: Literal["NORMAL", "WATCH", "DEGRADED", "CRITICAL"] = "NORMAL"
    if ece_val >= critical_ece:
        status = "CRITICAL"
    elif ece_val >= degraded_ece:
        status = "DEGRADED"
    elif ece_val >= watch_ece:
        status = "WATCH"

    return CalibrationMonitorReport(
        status=status,
        labeled_count=len(yt),
        brier_score=round(brier_val, 6),
        ece=round(ece_val, 6),
        mean_pred_prob=round(mean_p, 6),
        empirical_positive_rate=round(emp_pos, 6),
        calibration_gap=round(gap, 6),
        message=f"Evaluated across {len(yt)} matured labeled outcomes.",
    )
