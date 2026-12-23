"""Tests for RiskFusionService, LocalPayerRiskProvider, fallbacks, Part 1 adapter, and ModelRegistry."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest

from ai.fusion.risk_fusion import RiskFusionService
from ai.inference.provider import (
    LocalPayerRiskProvider,
    Part1PayerModelAdapter,
    PaymentRiskContext,
    SnapshotBeneficiaryRiskProvider,
)
from ai.inference.registry import LocalModelRegistry, ModelPromotionError
from ai.reproducibility import AI_ROOT
from ai.schemas.model_schema import CalibrationMetadata, ModelManifest
from ai.schemas.prediction_schema import BeneficiaryRiskAssessment, PayerRiskAssessment
from prahari.domain.features.schema import FeatureSchemaFs1
from prahari.domain.scoring import SessionSignals


def _sample_fs1(*, risky: bool = False) -> FeatureSchemaFs1:
    return FeatureSchemaFs1(
        out_count_1h=5 if risky else 1,
        out_count_24h=8 if risky else 2,
        out_sum_24h_paise=4_000_000 if risky else 120_000,
        new_payees_7d=4 if risky else 1,
        payer_amount_stats_n=12,
        payer_amount_mean_log=6.5,
        payer_amount_m2_log=1.5,
        payer_median_daily_outflow_30d_paise=100_000,
        first_time_payee=risky,
        payee_payment_count=0 if risky else 12,
        payee_total_paise=0 if risky else 1_500_000,
        payee_whitelisted_effective=not risky,
        payee_account_age_days=2 if risky else 400,
        payee_account_type_class="INDIVIDUAL" if risky else "VERIFIED_MERCHANT",
        payee_verified_merchant=not risky,
        payee_local_mule_score=0.90 if risky else 0.08,
        payee_consortium_level="CONFIRMED_MULE" if risky else None,
        payee_mobile_risk_level="REVOKED" if risky else None,
        payee_revoked_mobile=risky,
        liquidity_event_72h=risky,
    )


def test_risk_fusion_handles_missing_and_stale_beneficiary_cleanly() -> None:
    now = datetime(2026, 11, 20, 10, 0, tzinfo=UTC)
    payer = PayerRiskAssessment(
        model_version="payer-lgbm-v1",
        calibrator_version="cal-isotonic-v1",
        feature_schema_version="fs-1",
        raw_score=0.78,
        calibrated_score=0.80,
        risk_band="HIGH",
        status="AVAILABLE",
        prediction_timestamp=now,
    )
    missing_ben = BeneficiaryRiskAssessment(beneficiary_ref="acct-ben", status="UNAVAILABLE")
    svc = RiskFusionService()
    combined_missing = svc.combine(payer, missing_ben)
    assert combined_missing.confidence_status == "MEDIUM"
    assert "beneficiary:UNAVAILABLE" in combined_missing.missing_signals
    assert combined_missing.combined_assessment.score == pytest.approx(0.80, abs=1e-6)
    assert combined_missing.policy_evaluation_required is True

    stale_ben = BeneficiaryRiskAssessment(
        beneficiary_ref="acct-ben",
        score=0.90,
        risk_band="HIGH",
        status="STALE",
        computed_at=now - timedelta(hours=36),
    )
    combined_stale = svc.combine(payer, stale_ben)
    assert combined_stale.confidence_status == "MEDIUM"
    assert combined_stale.combined_assessment.score < 0.85

    revoked_ben = BeneficiaryRiskAssessment(
        beneficiary_ref="acct-ben",
        score=0.20,
        status="AVAILABLE",
        revoked_mobile=True,
        consortium_level="CONFIRMED_MULE",
    )
    combined_revoked = svc.combine(
        payer.model_copy(update={"calibrated_score": 0.15, "risk_band": "LOW"}),
        revoked_ben,
    )
    assert combined_revoked.combined_assessment.risk_band == "HIGH"
    assert "PAYEE_CONSORTIUM_CONFIRMED" in combined_revoked.combined_assessment.reason_codes

    # A consortium CLEARED status suppresses only the consortium prior: a revoked mobile is
    # independent evidence and must still drive the score (it previously returned 0.20).
    cleared_but_revoked = BeneficiaryRiskAssessment(
        beneficiary_ref="acct-ben",
        score=0.20,
        status="AVAILABLE",
        revoked_mobile=True,
        consortium_level="CLEARED",
    )
    combined_cleared = svc.combine(
        payer.model_copy(update={"calibrated_score": 0.15, "risk_band": "LOW"}),
        cleared_but_revoked,
    )
    assert combined_cleared.beneficiary_assessment.score == pytest.approx(0.95)
    assert combined_cleared.combined_assessment.risk_band == "HIGH"
    cleared_only = cleared_but_revoked.model_copy(update={"revoked_mobile": False})
    assert svc.combine(payer, cleared_only).beneficiary_assessment.score == pytest.approx(0.20)


@pytest.mark.asyncio
async def test_local_payer_provider_and_part1_adapter_work_and_fallback(tmp_path: Path) -> None:
    manifest_path = AI_ROOT / "artifacts" / "manifests" / "payer-lgbm-v1.manifest.json"
    provider = LocalPayerRiskProvider(manifest_path=manifest_path, prefer_onnx=True, require_approved=False)

    now = datetime(2026, 11, 20, 14, 0, tzinfo=UTC)
    ctx_risky = PaymentRiskContext(
        tenant_id=uuid4(),
        payer_account_id=uuid4(),
        features=_sample_fs1(risky=True),
        amount_paise=4_500_000,
        customer_age_years=64,
        hour_ist=19,
        session=SessionSignals(
            on_active_call=True,
            call_duration_seconds=420,
            screen_share_active=True,
            remote_access_app_present=True,
            new_device=True,
        ),
        event_ts=now,
    )
    res_risky = await provider.score_payment(ctx_risky)
    assert res_risky.status == "AVAILABLE"
    assert len(res_risky.explanation.top_reasons) <= 3
    assert res_risky.inference_duration_ms < 100.0

    ctx_safe = PaymentRiskContext(
        tenant_id=uuid4(),
        payer_account_id=uuid4(),
        features=_sample_fs1(risky=False),
        amount_paise=50_000,
        customer_age_years=35,
        hour_ist=14,
        session=SessionSignals(),
        event_ts=now,
    )
    res_safe = await provider.score_payment(ctx_safe)
    assert res_safe.status == "AVAILABLE"
    assert res_risky.calibrated_score > res_safe.calibrated_score

    # Part 1 Protocol adapter compatibility
    part1_adapter = Part1PayerModelAdapter(provider, clock_fn=lambda: now)
    score_res = part1_adapter.score(
        features=_sample_fs1(risky=True),
        amount_paise=4_500_000,
        customer_age_years=64,
        hour_ist=19,
        session=SessionSignals(
            on_active_call=True,
            call_duration_seconds=420,
            screen_share_active=True,
            remote_access_app_present=True,
            new_device=True,
        ),
    )
    assert 0.0 <= score_res.score <= 1.0
    assert score_res.model_label == "payer_app_risk@payer-lgbm-v1"

    # Explicit fallback when artifact fails/missing
    fb_provider = LocalPayerRiskProvider(manifest_path=tmp_path / "missing.manifest.json")
    fb_res = await fb_provider.score_payment(ctx_risky)
    assert fb_res.status == "FALLBACK_USED"
    assert fb_res.calibrated_score > 0.0

    # Snapshot beneficiary provider handles stale vs missing snapshots
    tenant_id = uuid4()
    ben_id = uuid4()
    ben_provider = SnapshotBeneficiaryRiskProvider(
        snapshots={
            (tenant_id, ben_id): (
                0.65,
                "mule-hybrid-v1",
                now - timedelta(hours=30),
                ["FAN_IN_SPIKE"],
            )
        },
        max_age_hours=24,
        now_fn=lambda: now,
    )
    got_ben = await ben_provider.get_risk(ben_id, tenant_id)
    assert got_ben.status == "STALE"


def test_model_registry_lifecycle_gates_and_rollback(tmp_path: Path) -> None:
    registry = LocalModelRegistry(registry_dir=tmp_path / "manifests")
    now = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
    cal = CalibrationMetadata(
        calibrator_version="cal-v1",
        method="isotonic",
        calibration_dataset="scamworld-v1",
        calibration_timestamp=now,
        brier_score=0.01,
        ece=0.01,
    )
    m1 = ModelManifest(
        model_name="payer_app_risk",
        model_version="payer-lgbm-v1",
        model_type="LIGHTGBM",
        kind="PAYER_APP",
        dataset_version="scamworld-v1",
        feature_schema_version="fs-1",
        training_code_commit="abc123",
        training_config={"seed": 42},
        random_seed=42,
        training_timestamp=now,
        metrics={"pr_auc": 0.98},
        calibration=cal,
        artifact_path="a.pkl",
        artifact_sha256="deadbeef",
        leakage_checks_passed=False,
    )
    # A manifest with failing leakage checks is now refused at registration (it used to be
    # stored and only blocked at promotion), so it can never reach the promotion path at all.
    with pytest.raises(ModelPromotionError, match="leakage_checks_passed"):
        registry.register(m1)
    with pytest.raises(FileNotFoundError):
        registry.get("payer-lgbm-v1")

    # Fix leakage check & add model card -> promote & deploy v1
    # Deployment now needs an explicit APPROVED step by someone other than the trainer
    # (P3 item 26), so the test registers a trainer and approves before deploying.
    m1_ok = m1.model_copy(update={"leakage_checks_passed": True, "model_card_path": "docs/MODEL_CARD.md"})
    registry.register(m1_ok, registered_by="trainer-1")
    registry.promote(model_version="payer-lgbm-v1", target_state="APPROVED", approved_by="ami")
    dep1 = registry.promote(model_version="payer-lgbm-v1", target_state="DEPLOYED", approved_by="ami")
    assert dep1.approval_state == "DEPLOYED"

    # Deploy v2 -> auto-retires v1
    m2 = m1_ok.model_copy(update={"model_version": "payer-lgbm-v2", "metrics": {"pr_auc": 0.99}})
    registry.register(m2, registered_by="trainer-1")
    registry.promote(model_version="payer-lgbm-v2", target_state="APPROVED", approved_by="ami")
    dep2 = registry.promote(model_version="payer-lgbm-v2", target_state="DEPLOYED", approved_by="ami")
    assert dep2.approval_state == "DEPLOYED"
    assert registry.get("payer-lgbm-v1").approval_state == "RETIRED"

    # Rollback to v1
    rolled = registry.rollback(
        kind="PAYER_APP", target_version="payer-lgbm-v1", actor="oncall", reason="drift"
    )
    assert rolled.model_version == "payer-lgbm-v1"
    assert rolled.approval_state == "DEPLOYED"
    assert rolled.rollback_from_version == "payer-lgbm-v2"
    assert registry.get("payer-lgbm-v2").approval_state == "RETIRED"


def test_part1_adapter_reports_only_risk_raising_reasons() -> None:
    """A SHAP item that lowered the score is never a fired indicator or customer-facing reason."""
    from ai.schemas.explanation_schema import ReasonContributionItem
    from ai.schemas.prediction_schema import PayerExplanationBlock

    now = datetime(2026, 11, 20, 14, 0, tzinfo=UTC)
    raised = ReasonContributionItem(
        code="ACTIVE_CALL",
        direction="INCREASED_RISK",
        feature_name="session_on_active_call",
        attribution_value=0.4,
        analyst_text="call active",
    )
    lowered = ReasonContributionItem(
        code="FIRST_TIME_PAYEE",
        direction="DECREASED_RISK",
        feature_name="first_time_payee",
        attribution_value=-0.2,
        analyst_text="known payee lowered risk",
    )

    class _Stub:
        _loaded = None

        def score_payment_sync(self, _ctx: object) -> PayerRiskAssessment:
            return PayerRiskAssessment(
                model_version="payer-lgbm-v1",
                feature_schema_version="fs-1",
                raw_score=0.3,
                calibrated_score=0.3,
                risk_band="LOW",
                prediction_timestamp=now,
                explanation=PayerExplanationBlock(top_reasons=[raised, lowered]),
            )

    adapter = Part1PayerModelAdapter(_Stub(), clock_fn=lambda: now)  # type: ignore[arg-type]
    res = adapter.score(
        features=_sample_fs1(),
        amount_paise=50_000,
        customer_age_years=30,
        hour_ist=12,
        session=SessionSignals(),
    )
    assert res.top_reasons == ("ACTIVE_CALL",)
    assert res.fired_indicators == ("session_on_active_call",)
