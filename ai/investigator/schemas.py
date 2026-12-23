"""Strict Pydantic contracts for PRAHARI's read-only grounded AI Investigator."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from ai.rag.citations import RagCitation
from prahari.domain.enums import ActorType, DraftKind, Language
from prahari.domain.investigator import EvidenceItem
from prahari.ports.investigator import CreateDraftCmd, EvidenceBundle, InvestigatorActor

ClaimType = Literal[
    "OBSERVED_FACT",
    "INFERRED_RISK_INDICATOR",
    "POLICY_REQUIREMENT",
    "MISSING_EVIDENCE_OR_UNCERTAINTY",
    "RECOMMENDED_NEXT_ACTION",
]


class StructuredClaim(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claim_id: str
    statement: str = Field(min_length=1, max_length=2000)
    claim_type: ClaimType
    evidence_ids: list[str] = Field(default_factory=list)
    policy_chunk_ids: list[str] = Field(default_factory=list)


class ConflictingSignal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    signal_pair: str
    description: str
    supporting_evidence_ids: list[str] = Field(default_factory=list)


class EvidenceGap(BaseModel):
    model_config = ConfigDict(extra="forbid")

    gap_code: str
    description: str
    impact: str


class InvestigationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tenant_id: UUID
    case_id: UUID
    actor_id: str = Field(min_length=1, max_length=120)
    draft_kind: DraftKind = DraftKind.CASE_NARRATIVE
    language: Language = Language.EN
    question: str = Field(
        default="Prepare an evidence-grounded fraud investigation summary.",
        max_length=2000,
    )
    exclude_draft_regulations: bool = False
    # The graph plans 10 read-only tool calls; a smaller budget records a TOOL_BUDGET_EXHAUSTED gap.
    max_tool_steps: int = Field(default=10, ge=1, le=12)


class InvestigationDraftOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: UUID
    tenant_id: UUID
    draft_kind: DraftKind
    language: Language
    executive_summary: str
    narrative_markdown: str
    claims: list[StructuredClaim] = Field(default_factory=list)
    evidence_ids_used: list[str] = Field(default_factory=list)
    policy_citations: list[RagCitation] = Field(default_factory=list)
    conflicting_signals: list[ConflictingSignal] = Field(default_factory=list)
    missing_evidence: list[EvidenceGap] = Field(default_factory=list)
    requires_human_review: Literal[True] = True
    validation_passed: bool
    validation_errors: list[str] = Field(default_factory=list)
    tool_calls_executed: list[str] = Field(default_factory=list)
    injection_attempts_detected: list[str] = Field(default_factory=list)
    blocked_actions_attempted: list[str] = Field(default_factory=list)
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    def to_part1_create_draft_cmd(
        self,
        evidence_bundle: EvidenceBundle,
        *,
        tenant_code: str = "SYNTH",
        actor_id: str = "prahari-langgraph-investigator",
        model_label: str = "prahari-grounded-investigator-v1",
        prompt_version: str = "inv-prompt-v1",
    ) -> CreateDraftCmd:
        """Convert validated AI draft output into Part 1 InvestigatorService CreateDraftCmd.

        Only claims backed by evidence from this bundle are carried over. A claim is never
        re-pointed at unrelated evidence, and a draft that failed validation is refused.
        """
        from prahari.domain.investigator import DraftClaim

        if not self.validation_passed:
            msg = "Refusing to submit an investigator draft that failed grounding validation"
            raise ValueError(msg)
        valid_ev = {item.evidence_id for item in evidence_bundle.items}
        claims_out: list[DraftClaim] = []
        for cl in self.claims:
            ev_list = [eid for eid in cl.evidence_ids if eid in valid_ev]
            if ev_list:
                claims_out.append(DraftClaim(text=cl.statement, evidence_ids=tuple(ev_list)))

        actor = InvestigatorActor(
            tenant_id=self.tenant_id,
            tenant_code=tenant_code,
            actor_type=ActorType.AGENT,
            actor_id=actor_id,
            user_id=None,
        )
        return CreateDraftCmd(
            actor=actor,
            case_id=self.case_id,
            kind=self.draft_kind,
            language=self.language,
            model=model_label,
            prompt_version=prompt_version,
            body=self.narrative_markdown,
            claims=tuple(claims_out),
            now=self.generated_at,
        )


class CaseInvestigationRecord(BaseModel):
    """Sanitized synthetic case record consumed by read-only Investigator tools."""

    model_config = ConfigDict(extra="forbid")

    tenant_id: UUID
    case_id: UUID
    case_number: str
    status: str = "OPEN"
    priority: str = "HIGH"
    summary: str
    evidence_items: list[EvidenceItem] = Field(default_factory=list)
    transactions: list[dict[str, Any]] = Field(default_factory=list)
    risk_evaluation: dict[str, Any] = Field(default_factory=dict)
    payer_shap_reasons: list[dict[str, Any]] = Field(default_factory=list)
    beneficiary_risk: dict[str, Any] = Field(default_factory=dict)
    graph_neighbourhood: dict[str, Any] = Field(default_factory=dict)
    fund_trace: list[dict[str, Any]] = Field(default_factory=list)
    hold_history: list[dict[str, Any]] = Field(default_factory=list)
