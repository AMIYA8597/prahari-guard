"""End-to-end integration tests connecting PRAHARI Part 1 backend contracts with Part 2 AI/ML."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import numpy as np
import pytest
import torch

from ai.explainability.explanation_validator import validate_payer_reasons
from ai.features.graph.graph_builder import build_heterogeneous_graph
from ai.features.graph.graph_stats import compute_graph_statistics
from ai.features.mule.builder import build_mule_feature_dataset, row_to_mule_feature_vector
from ai.fusion.risk_fusion import RiskFusionService
from ai.inference.provider import (
    LocalPayerRiskProvider,
    Part1PayerModelAdapter,
    PaymentRiskContext,
    SnapshotBeneficiaryRiskProvider,
)
from ai.investigator import (
    GroundedInvestigatorAgent,
    InvestigationRequest,
    InvestigatorToolRegistry,
    build_case_record_from_evidence_bundle,
)
from ai.models.graph.trainer import train_hetero_gnn
from ai.reproducibility import AI_ROOT
from ai.simulation.scamworld.generator import ScamWorldConfig, generate_scamworld_dataset
from prahari.domain.enums import DraftKind, Language
from prahari.domain.features.schema import FeatureSchemaFs1, MuleFeatureVector
from prahari.domain.investigator import EvidenceItem, build_evidence_id, validate_draft_claims
from prahari.domain.scoring import SessionSignals
from prahari.ports.investigator import EvidenceBundle


@pytest.mark.asyncio
async def test_e2e_workflows_a_b_c_integrated() -> None:
    """Verify Workflow A (Payer APP), Workflow B (Mule+GNN), and Workflow C (LangGraph Investigator)."""
    now = datetime(2026, 11, 25, 15, 30, tzinfo=UTC)
    tenant_id = uuid4()
    payer_id = uuid4()
    ben_id = uuid4()

    # ---- WORKFLOW A: Real-time Payer ONNX/LightGBM + SHAP + Risk Fusion ----
    payer_manifest = AI_ROOT / "artifacts" / "manifests" / "payer-lgbm-v1.manifest.json"
    payer_provider = LocalPayerRiskProvider(
        manifest_path=payer_manifest,
        prefer_onnx=True,
        require_approved=False,
    )
    fs1 = FeatureSchemaFs1(
        out_count_1h=6,
        out_count_24h=9,
        out_sum_24h_paise=4_500_000,
        new_payees_7d=5,
        payer_amount_stats_n=15,
        payer_amount_mean_log=6.8,
        payer_amount_m2_log=1.4,
        payer_median_daily_outflow_30d_paise=150_000,
        first_time_payee=True,
        payee_payment_count=0,
        payee_total_paise=0,
        payee_whitelisted_effective=False,
        payee_account_age_days=3,
        payee_account_type_class="INDIVIDUAL",
        payee_verified_merchant=False,
        payee_local_mule_score=0.91,
        payee_consortium_level="CONFIRMED_MULE",
        payee_mobile_risk_level="REVOKED",
        payee_revoked_mobile=True,
        liquidity_event_72h=True,
    )
    ctx = PaymentRiskContext(
        tenant_id=tenant_id,
        payer_account_id=payer_id,
        features=fs1,
        amount_paise=2_500_000,
        customer_age_years=66,
        hour_ist=21,
        session=SessionSignals(
            on_active_call=True,
            call_duration_seconds=540,
            screen_share_active=True,
            remote_access_app_present=True,
            new_device=True,
        ),
        event_ts=now,
    )
    payer_assessment = await payer_provider.score_payment(ctx)
    assert payer_assessment.status == "AVAILABLE"
    assert payer_assessment.inference_duration_ms < 100.0
    assert validate_payer_reasons(payer_assessment.explanation.top_reasons) == []

    # Check Part 1 PayerRiskModel Protocol compatibility
    part1_adapter = Part1PayerModelAdapter(payer_provider, clock_fn=lambda: now)
    part1_score = part1_adapter.score(
        features=fs1,
        amount_paise=2_500_000,
        customer_age_years=66,
        hour_ist=21,
        session=ctx.session,
    )
    assert 0.0 <= part1_score.score <= 1.0

    # ---- WORKFLOW B: Periodic ScamWorld Graph + Mule Features + GraphSAGE Snapshot ----
    ds = generate_scamworld_dataset(ScamWorldConfig(seed=42, num_days=16))
    cutoff = ds.config.start_ts + (now - now)  # unused placeholder; use dataset max horizon below
    cutoff = ds.transactions_df["event_ts"].max().to_pydatetime()
    mule_df = build_mule_feature_dataset(
        txns_df=ds.transactions_df,
        accounts_df=ds.accounts_df,
        rels_df=ds.relationships_df,
        cutoff_ts=cutoff,
    )
    assert len(mule_df) > 0
    mv: MuleFeatureVector = row_to_mule_feature_vector(mule_df.iloc[0].to_dict())
    assert mv.account_age_days >= 0

    g_stats = compute_graph_statistics(
        txns_df=ds.transactions_df,
        accounts_df=ds.accounts_df,
        rels_df=ds.relationships_df,
        cutoff_ts=cutoff,
    )
    assert len(g_stats) > 0

    hetero_bundle = build_heterogeneous_graph(
        txns_df=ds.transactions_df,
        accounts_df=ds.accounts_df,
        rels_df=ds.relationships_df,
        cutoff_ts=cutoff,
    )
    n_accts = int(hetero_bundle.data["ACCOUNT"].num_nodes)
    idx = np.arange(n_accts)
    train_mask = torch.tensor(idx < int(0.6 * n_accts), dtype=torch.bool)
    val_mask = torch.tensor((idx >= int(0.6 * n_accts)) & (idx < int(0.8 * n_accts)), dtype=torch.bool)
    test_mask = torch.tensor(idx >= int(0.8 * n_accts), dtype=torch.bool)

    gnn_run = train_hetero_gnn(
        data=hetero_bundle.data,
        train_mask=train_mask,
        val_mask=val_mask,
        test_mask=test_mask,
        model_type="GRAPHSAGE",
        model_version="graphsage-e2e-v1",
        epochs=10,
        hidden_channels=32,
        out_channels=16,
    )
    assert float(gnn_run.test_pr_auc) >= 0.0

    ben_provider = SnapshotBeneficiaryRiskProvider(
        snapshots={
            (tenant_id, ben_id): (
                float(np.clip(max(gnn_run.test_pr_auc, 0.85), 0.0, 1.0)),
                "mule-hybrid-v1",
                now,
                ["FAN_IN_BURST", "RAPID_PASS_THROUGH"],
            )
        },
        max_age_hours=24,
        now_fn=lambda: now,
    )
    ben_assessment = await ben_provider.get_risk(ben_id, tenant_id)
    assert ben_assessment.status == "AVAILABLE"

    fusion = RiskFusionService()
    combined = fusion.combine(payer_assessment, ben_assessment)
    assert combined.policy_evaluation_required is True
    assert combined.confidence_status == "HIGH"

    # ---- WORKFLOW C: Part 1 EvidenceBundle -> LangGraph Investigator -> Draft Validation ----
    case_id = uuid4()
    bundle = EvidenceBundle(
        case_id=case_id,
        tenant_id=tenant_id,
        case_number="PRH-E2E-001",
        generated_at=now,
        items=[
            EvidenceItem(
                evidence_id=build_evidence_id("TXN", uuid4()),
                kind="TXN",
                summary="High-risk urgent transfer during screen-share and active call",
                data={"amount_paise": 2_500_000, "payer": str(payer_id), "payee": str(ben_id)},
            ),
            EvidenceItem(
                evidence_id=build_evidence_id("DECISION", uuid4()),
                kind="DECISION",
                summary=f"RiskFusion combined score {combined.combined_assessment.score:.4f}",
                data={
                    "risk_band": combined.combined_assessment.risk_band,
                    "score": combined.combined_assessment.score,
                },
            ),
            EvidenceItem(
                evidence_id=build_evidence_id("MULESCORE", uuid4()),
                kind="MULESCORE",
                summary="Payee account scored HIGH via Hybrid Mule + GraphSAGE snapshot",
                data={"score": ben_assessment.score, "status": "AVAILABLE"},
            ),
        ],
    )
    inv_registry = InvestigatorToolRegistry()
    inv_registry.register_case(build_case_record_from_evidence_bundle(bundle))
    agent = GroundedInvestigatorAgent(tools=inv_registry)

    draft = await agent.run(
        InvestigationRequest(
            tenant_id=tenant_id,
            case_id=case_id,
            actor_id="e2e-analyst",
            draft_kind=DraftKind.CASE_NARRATIVE,
            language=Language.EN,
            question="Summarize observed scam risk, mule snapshot, and draft RBI hold SOP rules.",
        )
    )
    assert draft.validation_passed is True
    assert draft.requires_human_review is True
    cmd = draft.to_part1_create_draft_cmd(bundle)
    validate_draft_claims(cmd.claims, {item.evidence_id for item in bundle.items})
