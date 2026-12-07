"""Prediction & feature-schema compatibility validation for real-time inference."""

from __future__ import annotations

import numpy as np

from ai.schemas.model_schema import ModelManifest
from ai.schemas.prediction_schema import PayerRiskAssessment


def validate_schema_compatibility(manifest: ModelManifest, expected_schema_version: str) -> None:
    """Verify model manifest feature schema matches serving input schema."""
    if manifest.feature_schema_version != expected_schema_version:
        msg = (
            f"Feature schema mismatch for {manifest.model_version}: "
            f"expected {expected_schema_version!r}, got {manifest.feature_schema_version!r}"
        )
        raise ValueError(msg)


def validate_prediction_score(score: float) -> float:
    """Verify predicted probability is finite and bounded in [0, 1]."""
    if not np.isfinite(score) or score < 0.0 or score > 1.0:
        msg = f"Invalid model prediction score: {score!r}"
        raise ValueError(msg)
    return float(score)


def validate_payer_assessment(assessment: PayerRiskAssessment) -> PayerRiskAssessment:
    """Validate finite scores and bounded SHAP reason list."""
    validate_prediction_score(assessment.raw_score)
    validate_prediction_score(assessment.calibrated_score)
    if len(assessment.explanation.top_reasons) > 5:
        msg = "Explanation top_reasons exceeded maximum bound"
        raise ValueError(msg)
    return assessment
