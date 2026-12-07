"""Safe auditable fallback scoring when primary ML models fail, time out, or fail schema checks."""

from __future__ import annotations

from datetime import datetime

from ai.reproducibility import REPO_ROOT, get_ai_logger
from ai.schemas.explanation_schema import ReasonContributionItem
from ai.schemas.prediction_schema import PayerExplanationBlock, PayerRiskAssessment
from prahari.adapters.models.yaml_loader import load_baseline_payer_model
from prahari.domain.features.schema import FeatureSchemaFs1
from prahari.domain.scoring import SessionSignals, risk_band

_LOG = get_ai_logger("prahari.ai.fallback")


def evaluate_payer_fallback(
    *,
    fs1: FeatureSchemaFs1,
    amount_paise: int,
    customer_age_years: int | None,
    hour_ist: int,
    session: SessionSignals,
    prediction_timestamp: datetime,
    failure_reason: str,
) -> PayerRiskAssessment:
    """Fall back explicitly to Part 1 BaselinePayerModel with status='FALLBACK_USED'."""
    _LOG.warning("payer_model_fallback_triggered", reason=failure_reason)
    cfg_path = REPO_ROOT / "backend" / "config" / "models" / "baseline_payer_v1.yaml"
    baseline = load_baseline_payer_model(str(cfg_path))
    res = baseline.score(
        features=fs1,
        amount_paise=amount_paise,
        customer_age_years=customer_age_years,
        hour_ist=hour_ist,
        session=session,
    )
    reasons = [
        ReasonContributionItem(
            code=code,
            direction="INCREASED_RISK",
            feature_name=code.lower(),
            attribution_value=1.0,
            analyst_text=(
                f"Baseline heuristic indicator fired ({code}) during fallback mode: {failure_reason}."
            ),
        )
        for code in res.top_reasons[:3]
    ]
    return PayerRiskAssessment(
        model_name="payer_app_risk_fallback",
        model_version=baseline.model_label,
        calibrator_version=None,
        feature_schema_version="fs-1",
        raw_score=round(float(res.score), 6),
        calibrated_score=round(float(res.score), 6),
        risk_band=risk_band(float(res.score)),
        status="FALLBACK_USED",
        explanation=PayerExplanationBlock(top_reasons=reasons, explanation_version="baseline-fallback-v1"),
        prediction_timestamp=prediction_timestamp,
        inference_duration_ms=0.1,
        requires_policy_evaluation=True,
    )
