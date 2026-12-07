"""Prediction score distribution and alert-rate drift monitoring."""

from __future__ import annotations

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from ai.monitoring.data_drift import DriftSeverity, compute_psi


class PredictionDriftReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_kind: str
    reference_count: int = Field(ge=0)
    current_count: int = Field(ge=0)
    score_psi: float = Field(ge=0.0)
    mean_score_ref: float
    mean_score_cur: float
    mean_score_delta: float
    alert_rate_ref: float = Field(ge=0.0, le=1.0)
    alert_rate_cur: float = Field(ge=0.0, le=1.0)
    band_distribution_ref: dict[str, float]
    band_distribution_cur: dict[str, float]
    band_shift_max: float = Field(ge=0.0)
    severity: DriftSeverity


def _band_distribution(scores: np.ndarray, *, low_thr: float, high_thr: float) -> dict[str, float]:
    n = max(len(scores), 1)
    low = float(np.sum(scores < low_thr)) / n
    med = float(np.sum((scores >= low_thr) & (scores < high_thr))) / n
    high = float(np.sum(scores >= high_thr)) / n
    return {"LOW": round(low, 6), "MEDIUM": round(med, 6), "HIGH": round(high, 6)}


def evaluate_prediction_drift(
    ref_scores: np.ndarray,
    cur_scores: np.ndarray,
    *,
    model_kind: str = "PAYER_APP",
    band_low: float = 0.35,
    band_high: float = 0.70,
    alert_threshold: float = 0.70,
    watch_psi: float = 0.10,
    degraded_psi: float = 0.20,
    critical_psi: float = 0.30,
) -> PredictionDriftReport:
    """Compare current score distributions and risk-band rates against baseline."""
    ref = np.clip(np.asarray(ref_scores, dtype=float), 0.0, 1.0)
    cur = np.clip(np.asarray(cur_scores, dtype=float), 0.0, 1.0)
    ref = ref[np.isfinite(ref)]
    cur = cur[np.isfinite(cur)]

    score_psi = compute_psi(ref, cur)
    ref_mean = float(np.mean(ref)) if len(ref) else 0.0
    cur_mean = float(np.mean(cur)) if len(cur) else 0.0
    ref_alert = float(np.mean(ref >= alert_threshold)) if len(ref) else 0.0
    cur_alert = float(np.mean(cur >= alert_threshold)) if len(cur) else 0.0

    bands_ref = _band_distribution(ref, low_thr=band_low, high_thr=band_high)
    bands_cur = _band_distribution(cur, low_thr=band_low, high_thr=band_high)
    band_shift = max(abs(bands_cur[k] - bands_ref[k]) for k in ("LOW", "MEDIUM", "HIGH"))

    severity: DriftSeverity = "NORMAL"
    if score_psi >= critical_psi or band_shift >= 0.20:
        severity = "CRITICAL"
    elif score_psi >= degraded_psi or band_shift >= 0.12:
        severity = "DEGRADED"
    elif score_psi >= watch_psi or band_shift >= 0.06:
        severity = "WATCH"

    return PredictionDriftReport(
        model_kind=model_kind,
        reference_count=len(ref),
        current_count=len(cur),
        score_psi=round(score_psi, 6),
        mean_score_ref=round(ref_mean, 6),
        mean_score_cur=round(cur_mean, 6),
        mean_score_delta=round(cur_mean - ref_mean, 6),
        alert_rate_ref=round(ref_alert, 6),
        alert_rate_cur=round(cur_alert, 6),
        band_distribution_ref=bands_ref,
        band_distribution_cur=bands_cur,
        band_shift_max=round(band_shift, 6),
        severity=severity,
    )
