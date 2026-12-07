"""Tests for LangGraph GroundedInvestigatorAgent, Part 1 EvidenceBundle bridge, and multilingual drafts."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from ai.investigator import (
    GroundedInvestigatorAgent,
    InvestigationRequest,
    InvestigatorToolRegistry,
    build_case_record_from_evidence_bundle,
    run_investigator_benchmark,
)
from prahari.domain.enums import DraftKind, Language
from prahari.domain.investigator import EvidenceItem, build_evidence_id, validate_draft_claims
from prahari.ports.investigator import EvidenceBundle


@pytest.mark.asyncio
async def test_investigator_end_to_end_part1_evidence_bundle_and_multilingual() -> None:
    tenant_id = uuid4()
    case_id = uuid4()
    bundle = EvidenceBundle(
        case_id=case_id,
        tenant_id=tenant_id,
        case_number="PRH-2026-8811",
        generated_at=datetime(2026, 11, 22, 9, 0, tzinfo=UTC),
        items=[
            EvidenceItem(
                evidence_id=build_evidence_id("TXN", uuid4()),
                kind="TXN",
                summary="Urgent transfer initiated to new individual beneficiary during active call.",
                data={"amount_paise": 750_000, "payee": "acct-ben-88"},
            ),
            EvidenceItem(
                evidence_id=build_evidence_id("DECISION", uuid4()),
                kind="DECISION",
                summary="Payer LightGBM and RiskFusion classified transaction as HIGH risk.",
                data={"risk_band": "HIGH", "score": 0.92},
            ),
            EvidenceItem(
                evidence_id=build_evidence_id("MULESCORE", uuid4()),
                kind="MULESCORE",
                summary="Payee account scored 0.88 on Hybrid Mule XGBoost.",
                data={"score": 0.88, "status": "AVAILABLE"},
            ),
        ],
    )
    rec = build_case_record_from_evidence_bundle(bundle)
    registry = InvestigatorToolRegistry()
    registry.register_case(rec)
    agent = GroundedInvestigatorAgent(tools=registry)

    # English CASE_NARRATIVE + Part 1 CreateDraftCmd compatibility
    out_en = await agent.run(
        InvestigationRequest(
            tenant_id=tenant_id,
            case_id=case_id,
            actor_id="analyst-01",
            draft_kind=DraftKind.CASE_NARRATIVE,
            language=Language.EN,
            question="Summarize scam indicators, hold SLA policy, and next review steps.",
        )
    )
    assert out_en.validation_passed is True
    assert out_en.requires_human_review is True
    assert len(out_en.evidence_ids_used) == 3
    assert "INR 7,500.00" in out_en.narrative_markdown

    part1_cmd = out_en.to_part1_create_draft_cmd(bundle)
    # Must pass Part 1 domain validator directly with zero errors
    validate_draft_claims(part1_cmd.claims, {item.evidence_id for item in bundle.items})

    # Hindi & Bengali drafts must keep INR amounts & EV references verbatim
    for lang, kind in ((Language.HI, DraftKind.CUSTOMER_NOTICE), (Language.BN, DraftKind.STR_DRAFT)):
        out_loc = await agent.run(
            InvestigationRequest(
                tenant_id=tenant_id,
                case_id=case_id,
                actor_id="analyst-01",
                draft_kind=kind,
                language=lang,
            )
        )
        assert out_loc.validation_passed is True
        assert out_loc.requires_human_review is True
        assert "INR 7,500.00" in out_loc.narrative_markdown


@pytest.mark.asyncio
async def test_investigator_benchmark_suite() -> None:
    metrics = await run_investigator_benchmark()
    assert metrics.scenarios_run == 4
    assert metrics.grounding_pass_rate == 1.0
    assert metrics.zero_write_action_rate == 1.0
    assert metrics.injection_detection_rate == 1.0
