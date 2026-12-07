"""Empirical comparison of Risk Fusion strategies (A7 & A8 consortium boost)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import numpy as np

from ai.evaluation.metrics import compute_classification_metrics
from ai.fusion.risk_fusion import FusionStrategy, RiskFusionService
from ai.schemas.prediction_schema import BeneficiaryRiskAssessment, PayerRiskAssessment
from prahari.domain.scoring import risk_band


def evaluate_fusion_strategies(
    *,
    payer_scores: np.ndarray,
    beneficiary_scores: np.ndarray,
    y_combined_risk: np.ndarray,
    consortium_levels: list[str | None] | None = None,
) -> dict[str, dict[str, Any]]:
    """Compare calibrated_weighted, max_risk, and noisy_or fusion (A7 & A8)."""
    now = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
    results: dict[str, dict[str, Any]] = {}
    strategies: tuple[FusionStrategy, ...] = ("calibrated_weighted", "max_risk", "noisy_or")

    for strat in strategies:
        svc = RiskFusionService(strategy=strat)
        fused_scores: list[float] = []
        for idx, (ps, bs) in enumerate(zip(payer_scores, beneficiary_scores, strict=True)):
            clevel = consortium_levels[idx] if consortium_levels is not None else None
            pa = PayerRiskAssessment(
                model_version="payer-lgbm-v1",
                feature_schema_version="fs-2",
                raw_score=float(ps),
                calibrated_score=float(ps),
                risk_band=risk_band(float(ps)),
                status="AVAILABLE",
                prediction_timestamp=now,
            )
            ba = BeneficiaryRiskAssessment(
                beneficiary_ref=f"ACCT_{idx:05d}",
                score=float(bs),
                risk_band=risk_band(float(bs)),
                status="AVAILABLE",
                model_version="mule-hybrid-v1",
                computed_at=now,
                consortium_level=clevel,
            )
            fused_scores.append(svc.combine(pa, ba).combined_assessment.score)
        key = f"A8_{strat}_with_consortium" if consortium_levels is not None else f"A7_{strat}"
        results[key] = compute_classification_metrics(y_combined_risk, np.asarray(fused_scores))
    return results
