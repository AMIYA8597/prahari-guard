"""Structured real-time payer prediction helper matching Section 8.8 contract."""

from __future__ import annotations

from datetime import datetime
from time import perf_counter

import numpy as np

from ai.calibration.calibrator import ProbabilityCalibrator
from ai.explainability.payer_shap import PayerShapExplainer
from ai.models.payer.model import PayerLightGBMModel
from ai.schemas.explanation_schema import ReasonContributionItem
from ai.schemas.prediction_schema import PayerExplanationBlock, PayerRiskAssessment
from prahari.domain.scoring import risk_band


def predict_payer_assessment(
    *,
    model: PayerLightGBMModel,
    calibrator: ProbabilityCalibrator | None,
    explainer: PayerShapExplainer | None,
    x_row: np.ndarray,
    model_version: str,
    feature_schema_version: str,
    prediction_timestamp: datetime,
    language: str = "en",
) -> PayerRiskAssessment:
    """Produce calibrated score, risk band, and top-3 SHAP reasons for one payment."""
    t0 = perf_counter()
    row_2d = np.asarray(x_row, dtype=np.float32)
    if row_2d.ndim == 1:
        row_2d = row_2d.reshape(1, -1)

    raw_score = float(model.predict_proba(row_2d)[0])
    if calibrator is not None:
        cal_score = float(calibrator.predict_proba(np.asarray([raw_score]))[0])
        cal_ver = calibrator.calibrator_version
    else:
        cal_score = raw_score
        cal_ver = None

    reasons: list[ReasonContributionItem] = []
    if explainer is not None:
        reasons = explainer.explain_row(row_2d, top_k=3, language=language)

    dur_ms = (perf_counter() - t0) * 1000.0
    return PayerRiskAssessment(
        model_name="payer_app_risk",
        model_version=model_version,
        calibrator_version=cal_ver,
        feature_schema_version=feature_schema_version,
        raw_score=round(raw_score, 6),
        calibrated_score=round(cal_score, 6),
        risk_band=risk_band(cal_score),
        status="AVAILABLE",
        explanation=PayerExplanationBlock(top_reasons=reasons, explanation_version="shap-v1"),
        prediction_timestamp=prediction_timestamp,
        inference_duration_ms=round(dur_ms, 3),
        requires_policy_evaluation=True,
    )
