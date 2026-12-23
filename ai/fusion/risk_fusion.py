"""Separate RiskFusionService combining calibrated payer and beneficiary risk assessments."""

from __future__ import annotations

from typing import Literal

import numpy as np

from ai.fusion.confidence import compute_confidence_status
from ai.fusion.score_normalisation import adjust_for_staleness, clip_probability
from ai.schemas.prediction_schema import (
    BeneficiaryRiskAssessment,
    CombinedAssessmentSummary,
    CombinedRiskAssessment,
    ComponentAssessmentSummary,
    PayerRiskAssessment,
)
from prahari.domain.scoring import DEFAULT_CONSORTIUM_PRIOR, DEFAULT_MOBILE_PRIOR, risk_band

FusionStrategy = Literal["calibrated_weighted", "max_risk", "noisy_or"]


class RiskFusionService:
    """Combines payer APP risk and cached beneficiary risk without embedding policy actions."""

    def __init__(
        self,
        *,
        fusion_version: str = "fusion-v1",
        strategy: FusionStrategy = "calibrated_weighted",
        payer_weight: float = 0.55,
        beneficiary_weight: float = 0.45,
        payer_fallback_score: float = 0.50,
    ) -> None:
        self.fusion_version = fusion_version
        self.strategy = strategy
        self.payer_weight = payer_weight
        self.beneficiary_weight = beneficiary_weight
        self.payer_fallback_score = payer_fallback_score

    def _effective_beneficiary_score(self, ben: BeneficiaryRiskAssessment) -> float | None:
        candidates: list[float] = []
        if ben.score is not None:
            adj = adjust_for_staleness(ben.score, is_stale=(ben.status == "STALE"))
            candidates.append(adj)
        if ben.consortium_level and ben.consortium_level != "CLEARED":
            c_prior = DEFAULT_CONSORTIUM_PRIOR.get(ben.consortium_level)
            if c_prior is not None:
                candidates.append(c_prior)
        if ben.mobile_risk_level:
            m_prior = DEFAULT_MOBILE_PRIOR.get(ben.mobile_risk_level)
            if m_prior is not None:
                candidates.append(m_prior)
        if ben.revoked_mobile:
            candidates.append(0.95)
        if not candidates:
            return None
        # CLEARED only suppresses the consortium prior (handled above). A revoked or risky mobile
        # is independent evidence and must still raise the beneficiary score.
        return max(candidates)

    def combine(
        self,
        payer: PayerRiskAssessment,
        beneficiary: BeneficiaryRiskAssessment,
    ) -> CombinedRiskAssessment:
        """Fuse payer and beneficiary assessments while preserving explicit availability metadata."""
        payer_score: float | None = (
            None if payer.status in ("UNAVAILABLE", "INVALID") else clip_probability(payer.calibrated_score)
        )
        eff_payer = self.payer_fallback_score if payer_score is None else payer_score
        eff_ben = self._effective_beneficiary_score(beneficiary)

        if eff_ben is None:
            # Never pretend beneficiary is zero risk and AVAILABLE; keep payer score & flag missingness
            combined_score = eff_payer
        elif self.strategy == "max_risk":
            combined_score = max(eff_payer, eff_ben)
        elif self.strategy == "noisy_or":
            combined_score = 1.0 - (1.0 - eff_payer) * (1.0 - eff_ben)
        else:
            combined_score = float(
                np.clip(self.payer_weight * eff_payer + self.beneficiary_weight * eff_ben, 0.0, 1.0)
            )
            # Strong beneficiary consortium/revoked signal should not be diluted below HIGH
            if beneficiary.revoked_mobile or beneficiary.consortium_level == "CONFIRMED_MULE":
                combined_score = max(combined_score, eff_ben)

        confidence, contributing, missing = compute_confidence_status(payer.status, beneficiary.status)

        reason_codes: list[str] = [r.code for r in payer.explanation.top_reasons]
        reason_codes.extend(beneficiary.top_reasons)
        if beneficiary.consortium_level == "CONFIRMED_MULE" or beneficiary.revoked_mobile:
            reason_codes.append("PAYEE_CONSORTIUM_CONFIRMED")
        elif beneficiary.consortium_level == "SUSPECT":
            reason_codes.append("PAYEE_CONSORTIUM_SUSPECT")
        if missing:
            reason_codes.append("PARTIAL_SIGNAL_FUSION")
        deduped_reasons = list(dict.fromkeys(reason_codes))

        return CombinedRiskAssessment(
            fusion_version=self.fusion_version,
            payer_assessment=ComponentAssessmentSummary(
                score=round(payer_score, 6) if payer_score is not None else None,
                status=payer.status,
                model_version=payer.model_version,
            ),
            beneficiary_assessment=ComponentAssessmentSummary(
                score=round(eff_ben, 6) if eff_ben is not None else None,
                status=beneficiary.status,
                model_version=beneficiary.model_version,
            ),
            combined_assessment=CombinedAssessmentSummary(
                score=round(float(combined_score), 6),
                risk_band=risk_band(float(combined_score)),
                reason_codes=deduped_reasons,
            ),
            contributing_signals=contributing,
            missing_signals=missing,
            confidence_status=confidence,
            policy_evaluation_required=True,
        )
