"""Unit tests for pure investigator evidence validation, STR maker-checker, and payloads."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from prahari.core.errors import ForbiddenError, InvalidStateTransitionError, UnknownEvidenceError
from prahari.domain.enums import DraftStatus, HoldState, StrReportStatus
from prahari.domain.investigator import (
    DraftClaim,
    NcrpBuildContext,
    StrBuildContext,
    build_evidence_id,
    build_ncrp_payload,
    build_str_payload,
    validate_draft_claims,
    validate_draft_transition,
    validate_evidence_id,
    validate_ncrp_hold_state,
    validate_str_approval,
)


def test_evidence_id_building_and_draft_claim_validation_t_inv_02() -> None:
    """T-INV-02: Drafts citing unknown or empty evidence raise UnknownEvidenceError."""
    eid_txn = build_evidence_id("txn", uuid4())
    eid_hold = build_evidence_id("HOLD", uuid4())
    assert validate_evidence_id(eid_txn)[0] == "TXN"

    with pytest.raises(UnknownEvidenceError):
        build_evidence_id("BOGUS", uuid4())
    with pytest.raises(UnknownEvidenceError):
        validate_evidence_id("BAD-FORMAT")

    validate_draft_claims([DraftClaim("Rapid credit burst", (eid_txn, eid_hold))], {eid_txn, eid_hold})

    with pytest.raises(UnknownEvidenceError):
        validate_draft_claims([DraftClaim("Uncited claim", ())], {eid_txn})
    with pytest.raises(UnknownEvidenceError, match="EV:TXN:missing"):
        validate_draft_claims([DraftClaim("Hallucinated id", ("EV:TXN:missing",))], {eid_txn})


def test_draft_and_str_and_ncrp_state_guards_t_inv_04() -> None:
    """T-INV-04: STR requires distinct approver; draft/NCRP enforce legal states."""
    assert validate_draft_transition(DraftStatus.DRAFT, approve=True) is DraftStatus.APPROVED
    assert validate_draft_transition(DraftStatus.DRAFT, approve=False) is DraftStatus.REJECTED
    with pytest.raises(InvalidStateTransitionError):
        validate_draft_transition(DraftStatus.APPROVED, approve=True)

    maker, checker = uuid4(), uuid4()
    assert (
        validate_str_approval(
            current_status=StrReportStatus.DRAFT,
            created_by=maker,
            approver_id=checker,
        )
        is StrReportStatus.READY
    )
    with pytest.raises(ForbiddenError):
        validate_str_approval(
            current_status=StrReportStatus.DRAFT,
            created_by=maker,
            approver_id=maker,
        )
    with pytest.raises(InvalidStateTransitionError):
        validate_str_approval(
            current_status=StrReportStatus.READY,
            created_by=maker,
            approver_id=checker,
        )

    validate_ncrp_hold_state(HoldState.CONTINUED_REPORTED)
    with pytest.raises(InvalidStateTransitionError):
        validate_ncrp_hold_state(HoldState.PROPOSED)


def test_synthetic_str_and_ncrp_payload_disclaimers() -> None:
    """Synthetic STR & NCRP exports include formatted amounts and non-official disclaimers."""
    now = datetime(2026, 12, 4, 18, 0, tzinfo=UTC)
    str_p = build_str_payload(
        StrBuildContext(
            report_id=uuid4(),
            tenant_code="PRBA",
            case_id=uuid4(),
            case_number="PRBA-2026-0001",
            case_kind="MULE_SUSPECT",
            generated_at=now,
            total_flagged_paise=12_500_000,
            evidence_ids=("EV:TXN:1",),
            narrative="Fan-in followed by immediate ATM exit",
            indicators=("PAYEE_FAN_IN_HIGH",),
        )
    )
    assert "SYNTHETIC DEMO EXPORT ONLY" in str_p["disclaimer"]
    assert str_p["total_flagged_formatted"] == "₹1,25,000.00"

    ncrp_p = build_ncrp_payload(
        NcrpBuildContext(
            report_id=uuid4(),
            tenant_code="PRBA",
            hold_id=uuid4(),
            account_id=uuid4(),
            scope="ACCOUNT",
            amount_paise=None,
            basis="SUSPECTED_MULE_ACCOUNT",
            reason_codes=("PAYEE_MULE_SCORE_HIGH",),
            linked_txn_refs=("TXN-1",),
            ack_ref="NCRP-2026-991",
            generated_at=now,
        )
    )
    assert ncrp_p["hold_amount_formatted"] == "ACCOUNT_LEVEL"
    assert ncrp_p["ncrp_ack_ref"] == "NCRP-2026-991"
