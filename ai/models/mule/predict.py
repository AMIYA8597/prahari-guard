"""Account-level mule scoring prediction helper compatible with Part 1 MuleMonitorService."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import numpy as np

from ai.calibration.calibrator import ProbabilityCalibrator
from ai.models.mule.model import MuleXGBoostModel
from ai.schemas.prediction_schema import BeneficiaryRiskAssessment
from prahari.domain.scoring import risk_band


def predict_mule_account_assessment(
    *,
    account_ref: str,
    model: MuleXGBoostModel,
    calibrator: ProbabilityCalibrator | None,
    x_row: np.ndarray,
    model_version: str,
    computed_at: datetime,
    top_reasons: list[str] | None = None,
) -> BeneficiaryRiskAssessment:
    """Score one account's mule risk and emit a versioned BeneficiaryRiskAssessment."""
    row_2d = np.asarray(x_row, dtype=np.float32)
    if row_2d.ndim == 1:
        row_2d = row_2d.reshape(1, -1)
    raw = float(model.predict_proba(row_2d)[0])
    cal = float(calibrator.predict_proba(np.asarray([raw]))[0]) if calibrator else raw
    return BeneficiaryRiskAssessment(
        beneficiary_ref=account_ref,
        score=round(cal, 6),
        risk_band=risk_band(cal),
        status="AVAILABLE",
        model_version=model_version,
        computed_at=computed_at,
        top_reasons=list(top_reasons or []),
    )


def score_mule_batch(
    *,
    accounts_refs: list[str],
    model: MuleXGBoostModel,
    calibrator: ProbabilityCalibrator | None,
    x_mat: np.ndarray,
    model_version: str,
    computed_at: datetime,
) -> dict[str, Any]:
    """Batch-score accounts for periodic PostgreSQL mule_scores refresh."""
    raw = model.predict_proba(x_mat)
    cal = calibrator.predict_proba(raw) if calibrator else raw
    return {
        ref: BeneficiaryRiskAssessment(
            beneficiary_ref=ref,
            score=round(float(sc), 6),
            risk_band=risk_band(float(sc)),
            status="AVAILABLE",
            model_version=model_version,
            computed_at=computed_at,
        )
        for ref, sc in zip(accounts_refs, cal, strict=True)
    }
