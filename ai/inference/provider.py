"""Replaceable AI provider protocols & Part 1 PaymentScoringService/MuleMonitorService adapters."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import perf_counter
from typing import Any, Protocol
from uuid import UUID

import numpy as np

from ai.features.payer.builder import compute_online_payer_features_from_fs1, feature_dict_to_vector
from ai.features.versioning import PAYER_FEATURE_SCHEMA_VERSION
from ai.fusion.risk_fusion import RiskFusionService
from ai.inference.fallback import evaluate_payer_fallback
from ai.inference.loader import LoadedPayerArtifact, load_payer_artifact
from ai.inference.monitoring import InferenceLatencyTracker
from ai.inference.validation import validate_payer_assessment
from ai.schemas.explanation_schema import ReasonContributionItem
from ai.schemas.feature_schema import SignalAvailability
from ai.schemas.prediction_schema import (
    BeneficiaryRiskAssessment,
    CombinedRiskAssessment,
    PayerExplanationBlock,
    PayerRiskAssessment,
)
from prahari.domain.features.schema import FeatureSchemaFs1
from prahari.domain.scoring import ModelScoreResult, SessionSignals, risk_band


@dataclass(frozen=True, slots=True)
class PaymentRiskContext:
    """Context supplied to PayerRiskProvider."""

    tenant_id: UUID
    payer_account_id: UUID
    features: FeatureSchemaFs1
    amount_paise: int
    customer_age_years: int | None
    hour_ist: int
    session: SessionSignals
    event_ts: datetime
    language: str = "en"
    prev_txn_ts: datetime | None = None
    declared_monthly_credit_paise: int | None = None


class PayerRiskProvider(Protocol):
    async def score_payment(self, context: PaymentRiskContext) -> PayerRiskAssessment: ...


class BeneficiaryRiskProvider(Protocol):
    async def get_risk(self, beneficiary_id: UUID, institution_id: UUID) -> BeneficiaryRiskAssessment: ...


class RiskFusionProvider(Protocol):
    async def combine(
        self,
        payer: PayerRiskAssessment,
        beneficiary: BeneficiaryRiskAssessment,
    ) -> CombinedRiskAssessment: ...


class LocalPayerRiskProvider:
    """Real-time CPU payer scoring provider backed by ONNX/LightGBM with explicit safe fallback."""

    def __init__(
        self,
        *,
        manifest_path: str | Path | None = None,
        prefer_onnx: bool = True,
        require_approved: bool = False,
        timeout_ms: float = 50.0,
    ) -> None:
        self.timeout_ms = timeout_ms
        self.tracker = InferenceLatencyTracker(budget_inference_ms=10.0, budget_total_ms=100.0)
        self._loaded: LoadedPayerArtifact | None = None
        self._load_error: str | None = None
        if manifest_path is not None:
            try:
                self._loaded = load_payer_artifact(
                    manifest_path,
                    expected_schema_version=PAYER_FEATURE_SCHEMA_VERSION,
                    prefer_onnx=prefer_onnx,
                    require_approved=require_approved,
                    warmup=True,
                )
            except Exception as exc:
                self._load_error = str(exc)

    def score_payment_sync(self, context: PaymentRiskContext) -> PayerRiskAssessment:
        """Synchronous low-latency scoring path used by both async provider and Part 1 adapter."""
        t0 = perf_counter()
        if self._loaded is None:
            fb = evaluate_payer_fallback(
                fs1=context.features,
                amount_paise=context.amount_paise,
                customer_age_years=context.customer_age_years,
                hour_ist=context.hour_ist,
                session=context.session,
                prediction_timestamp=context.event_ts,
                failure_reason=self._load_error or "no_model_loaded",
            )
            self.tracker.record((perf_counter() - t0) * 1000.0, used_fallback=True)
            return fb

        try:
            feat_dict = compute_online_payer_features_from_fs1(
                fs1=context.features,
                amount_paise=context.amount_paise,
                event_ts=context.event_ts,
                session=context.session,
                prev_txn_ts=context.prev_txn_ts,
                declared_monthly_credit_paise=context.declared_monthly_credit_paise,
            )
            vec = feature_dict_to_vector(feat_dict)
            raw_score = self._loaded.predict_raw(vec)
            cal = self._loaded.calibrator
            cal_score = float(cal.predict_proba(np.asarray([raw_score]))[0]) if cal else raw_score

            elapsed_ms = (perf_counter() - t0) * 1000.0
            if elapsed_ms > self.timeout_ms:
                raise TimeoutError(
                    f"Inference exceeded timeout budget ({elapsed_ms:.2f}ms > {self.timeout_ms}ms)"
                )

            reasons: list[ReasonContributionItem] = []
            if self._loaded.explainer is not None:
                reasons = self._loaded.explainer.explain_row(vec, top_k=3, language=context.language)

            assessment = PayerRiskAssessment(
                model_name=self._loaded.manifest.model_name,
                model_version=self._loaded.manifest.model_version,
                calibrator_version=cal.calibrator_version if cal else None,
                feature_schema_version=self._loaded.manifest.feature_schema_version,
                raw_score=round(raw_score, 6),
                calibrated_score=round(cal_score, 6),
                risk_band=risk_band(cal_score),
                status="AVAILABLE",
                explanation=PayerExplanationBlock(top_reasons=reasons, explanation_version="shap-v1"),
                prediction_timestamp=context.event_ts,
                inference_duration_ms=round(elapsed_ms, 3),
                requires_policy_evaluation=True,
            )
            validate_payer_assessment(assessment)
            self.tracker.record(elapsed_ms, used_fallback=False)
            return assessment
        except Exception as exc:
            fb = evaluate_payer_fallback(
                fs1=context.features,
                amount_paise=context.amount_paise,
                customer_age_years=context.customer_age_years,
                hour_ist=context.hour_ist,
                session=context.session,
                prediction_timestamp=context.event_ts,
                failure_reason=str(exc),
            )
            self.tracker.record((perf_counter() - t0) * 1000.0, used_fallback=True)
            return fb

    async def score_payment(self, context: PaymentRiskContext) -> PayerRiskAssessment:
        return self.score_payment_sync(context)


class SnapshotBeneficiaryRiskProvider:
    """Beneficiary risk provider reading precomputed snapshots with staleness checks."""

    def __init__(
        self,
        snapshots: dict[tuple[UUID, UUID], tuple[float, str, datetime, list[str]]] | None = None,
        *,
        max_age_hours: int = 24,
        now_fn: Any = None,
    ) -> None:
        self._snapshots = snapshots or {}
        self.max_age = timedelta(hours=max_age_hours)
        self._now_fn = now_fn or (lambda: datetime.now(UTC))

    async def get_risk(self, beneficiary_id: UUID, institution_id: UUID) -> BeneficiaryRiskAssessment:
        entry = self._snapshots.get((institution_id, beneficiary_id))
        if entry is None:
            return BeneficiaryRiskAssessment(
                beneficiary_ref=str(beneficiary_id),
                score=None,
                risk_band=None,
                status="UNAVAILABLE",
                model_version=None,
                computed_at=None,
            )
        score, model_ver, computed_at, reasons = entry
        now = self._now_fn()
        status: SignalAvailability = "STALE" if (now - computed_at) > self.max_age else "AVAILABLE"
        return BeneficiaryRiskAssessment(
            beneficiary_ref=str(beneficiary_id),
            score=float(score),
            risk_band=risk_band(float(score)),
            status=status,
            model_version=model_ver,
            computed_at=computed_at,
            top_reasons=list(reasons),
        )


class AsyncRiskFusionAdapter:
    """Async RiskFusionProvider wrapping RiskFusionService."""

    def __init__(self, service: RiskFusionService | None = None) -> None:
        self.service = service or RiskFusionService()

    async def combine(
        self,
        payer: PayerRiskAssessment,
        beneficiary: BeneficiaryRiskAssessment,
    ) -> CombinedRiskAssessment:
        return self.service.combine(payer, beneficiary)


class Part1PayerModelAdapter:
    """Adapter implementing Part 1 `PayerRiskModel` Protocol for PaymentScoringService."""

    def __init__(self, provider: LocalPayerRiskProvider, *, clock_fn: Any = None) -> None:
        self._provider = provider
        self._clock_fn = clock_fn or (lambda: datetime.now(UTC))
        loaded = provider._loaded
        self.model_label = (
            f"{loaded.manifest.model_name}@{loaded.manifest.model_version}"
            if loaded is not None
            else "baseline_payer_fallback@1.0.0"
        )

    def score(
        self,
        *,
        features: FeatureSchemaFs1,
        amount_paise: int,
        customer_age_years: int | None,
        hour_ist: int,
        session: SessionSignals,
    ) -> ModelScoreResult:
        ctx = PaymentRiskContext(
            tenant_id=UUID(int=0),
            payer_account_id=UUID(int=0),
            features=features,
            amount_paise=amount_paise,
            customer_age_years=customer_age_years,
            hour_ist=hour_ist,
            session=session,
            event_ts=self._clock_fn(),
        )
        assessment = self._provider.score_payment_sync(ctx)
        # Only contributions that raised the score are reasons/fired indicators for Part 1;
        # risk-lowering SHAP items stay in the analyst explanation only.
        raising = [r for r in assessment.explanation.top_reasons if r.direction == "INCREASED_RISK"]
        top_codes = tuple(r.code for r in raising)
        return ModelScoreResult(
            score=float(assessment.calibrated_score),
            band=assessment.risk_band,
            model_label=f"{assessment.model_name}@{assessment.model_version}",
            top_reasons=top_codes,
            fired_indicators=tuple(r.feature_name for r in raising),
        )
