"""Pure investigator evidence-ID, claim grounding, and synthetic STR/NCRP payload builders."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final
from uuid import UUID

from prahari.core.errors import ForbiddenError, InvalidStateTransitionError, UnknownEvidenceError
from prahari.core.money import format_inr
from prahari.core.timeutil import ensure_utc
from prahari.domain.enums import DraftStatus, HoldState, StrReportStatus

EVIDENCE_KINDS: Final[frozenset[str]] = frozenset(
    {
        "TXN",
        "DECISION",
        "MULEFEAT",
        "MULESCORE",
        "ALERT",
        "HOLD",
        "HOLDEVT",
        "TRACE",
        "TRACEREC",
        "CONSORTIUM",
        "NOTE",
        "SOPRULE",
    }
)

_EVIDENCE_ID_RE = re.compile(r"^EV:([A-Z]+):([A-Za-z0-9_\-:.]+)$")


def build_evidence_id(kind: str, row_id: str | UUID) -> str:
    """Construct canonical evidence identifier `EV:<KIND>:<id>` (Section S10.4)."""
    upper = kind.upper()
    if upper not in EVIDENCE_KINDS:
        msg = f"Unsupported evidence kind: {kind!r}"
        raise UnknownEvidenceError(msg)
    return f"EV:{upper}:{row_id}"


def validate_evidence_id(evidence_id: str) -> tuple[str, str]:
    """Parse and validate syntax of one evidence ID (`EV:<KIND>:<id>`)."""
    match = _EVIDENCE_ID_RE.fullmatch(evidence_id.strip())
    if match is None or match.group(1) not in EVIDENCE_KINDS:
        msg = f"Malformed or unknown evidence ID: {evidence_id!r}"
        raise UnknownEvidenceError(msg)
    return match.group(1), match.group(2)


@dataclass(frozen=True, slots=True)
class EvidenceItem:
    """Single verifiable record included in a case evidence bundle."""

    evidence_id: str
    kind: str
    summary: str
    data: dict[str, Any]


@dataclass(frozen=True, slots=True)
class DraftClaim:
    """Grounded factual claim inside an investigator AI draft."""

    text: str
    evidence_ids: tuple[str, ...]


def validate_draft_claims(
    claims: Sequence[DraftClaim],
    valid_evidence_ids: Iterable[str],
) -> None:
    """Ensure every claim cites at least one existing evidence ID in the case bundle (T-INV-02)."""
    known = frozenset(valid_evidence_ids)
    unknown: list[str] = []
    for claim in claims:
        if not claim.evidence_ids:
            msg = "Every investigator draft claim must cite at least one evidence_id"
            raise UnknownEvidenceError(msg)
        for eid in claim.evidence_ids:
            if eid not in known:
                unknown.append(eid)
    if unknown:
        deduped = sorted(set(unknown))
        msg = f"Unknown evidence IDs cited by draft: {', '.join(deduped)}"
        raise UnknownEvidenceError(msg)


def validate_draft_transition(current: DraftStatus, *, approve: bool) -> DraftStatus:
    """Guard draft review transitions (`DRAFT -> APPROVED | REJECTED`)."""
    if current is not DraftStatus.DRAFT:
        msg = f"Draft cannot be reviewed from status {current.value}"
        raise InvalidStateTransitionError(msg)
    return DraftStatus.APPROVED if approve else DraftStatus.REJECTED


def validate_str_approval(
    *,
    current_status: StrReportStatus,
    created_by: UUID,
    approver_id: UUID,
) -> StrReportStatus:
    """Enforce STR maker-checker separation (`approved_by != created_by`) and status guard (T-INV-04)."""
    if current_status is not StrReportStatus.DRAFT:
        msg = f"STR report cannot be approved from status {current_status.value}"
        raise InvalidStateTransitionError(msg)
    if approver_id == created_by:
        msg = "Maker-checker violation: STR approver must differ from creator"
        raise ForbiddenError(msg)
    return StrReportStatus.READY


def validate_ncrp_hold_state(state: HoldState) -> None:
    """Ensure NCRP escalation report is generated only on active/continued/terminal holds."""
    if state in (HoldState.PROPOSED, HoldState.PENDING_SECOND_APPROVAL, HoldState.REJECTED_PROPOSAL):
        msg = f"Cannot create NCRP report for hold in pre-activation state {state.value}"
        raise InvalidStateTransitionError(msg)


@dataclass(frozen=True, slots=True)
class StrBuildContext:
    """Inputs for building a structured FIU-IND-style synthetic STR JSON payload."""

    report_id: UUID
    tenant_code: str
    case_id: UUID
    case_number: str
    case_kind: str
    generated_at: datetime
    total_flagged_paise: int
    evidence_ids: tuple[str, ...]
    narrative: str
    indicators: tuple[str, ...]


def build_str_payload(ctx: StrBuildContext) -> dict[str, Any]:
    """Produce structured synthetic STR export JSON (explicitly non-official format per FR-11)."""
    return {
        "schema_version": "prahari.str.synthetic.v1",
        "disclaimer": (
            "SYNTHETIC DEMO EXPORT ONLY — Structured JSON preview aligned to FIU-IND workflow; "
            "not an official statutory FIU-IND FINnet XML submission."
        ),
        "report_id": str(ctx.report_id),
        "reporting_entity_code": ctx.tenant_code,
        "case_id": str(ctx.case_id),
        "case_number": ctx.case_number,
        "case_kind": ctx.case_kind,
        "generated_at": ensure_utc(ctx.generated_at).isoformat(),
        "total_flagged_paise": ctx.total_flagged_paise,
        "total_flagged_formatted": format_inr(ctx.total_flagged_paise),
        "suspicion_indicators": list(ctx.indicators),
        "narrative": ctx.narrative,
        "cited_evidence_ids": list(ctx.evidence_ids),
    }


@dataclass(frozen=True, slots=True)
class NcrpBuildContext:
    """Inputs for building a structured synthetic NCRP-CFCFRMS JSON report."""

    report_id: UUID
    tenant_code: str
    hold_id: UUID
    account_id: UUID
    scope: str
    amount_paise: int | None
    basis: str
    reason_codes: tuple[str, ...]
    linked_txn_refs: tuple[str, ...]
    ack_ref: str | None
    generated_at: datetime


def build_ncrp_payload(ctx: NcrpBuildContext) -> dict[str, Any]:
    """Produce structured synthetic NCRP-CFCFRMS report JSON (non-official format per FR-11)."""
    extra: Mapping[str, Any] = (
        {
            "hold_amount_paise": ctx.amount_paise,
            "hold_amount_formatted": format_inr(ctx.amount_paise),
        }
        if ctx.amount_paise is not None
        else {"hold_amount_paise": None, "hold_amount_formatted": "ACCOUNT_LEVEL"}
    )
    return {
        "schema_version": "prahari.ncrp.synthetic.v1",
        "disclaimer": (
            "SYNTHETIC DEMO EXPORT ONLY — Structured JSON preview aligned to NCRP-CFCFRMS SOP; "
            "not a live MHA I4C submission."
        ),
        "report_id": str(ctx.report_id),
        "reporting_bank_code": ctx.tenant_code,
        "hold_id": str(ctx.hold_id),
        "account_id": str(ctx.account_id),
        "hold_scope": ctx.scope,
        "hold_basis": ctx.basis,
        "ncrp_ack_ref": ctx.ack_ref,
        "reason_codes": list(ctx.reason_codes),
        "linked_txn_refs": list(ctx.linked_txn_refs),
        "generated_at": ensure_utc(ctx.generated_at).isoformat(),
        **extra,
    }
