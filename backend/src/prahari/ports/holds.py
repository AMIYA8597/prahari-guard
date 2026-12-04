"""Repository port, records, and command dataclasses for SOP temporary debit holds and notices."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Protocol
from uuid import UUID

from prahari.core.pagination import Page
from prahari.domain.enums import (
    ActorType,
    ExplanationChannel,
    HoldBasis,
    HoldDecision,
    HoldScope,
    HoldState,
    LeaInstructionType,
    NoticeChannel,
    NoticeDeliveryStatus,
    Role,
    SopBreachKind,
)


@dataclass(frozen=True, slots=True)
class HoldActor:
    """Tenant + actor context for mutating SOP hold commands."""

    tenant_id: UUID
    actor_type: ActorType
    actor_id: str
    user_id: UUID | None
    roles: frozenset[Role] = frozenset()
    request_id: str | None = None


@dataclass(frozen=True, slots=True)
class HoldRecord:
    """Persisted SOP hold row projection."""

    id: UUID
    tenant_id: UUID
    case_id: UUID | None
    account_id: UUID
    scope: HoldScope
    amount_paise: int | None
    basis: HoldBasis
    linked_txn_refs: tuple[str, ...]
    reason_codes: tuple[str, ...]
    justification: str | None
    state: HoldState
    sop_version: str
    proposed_by: str
    proposed_at: datetime
    approved_by: UUID | None
    approved_at: datetime | None
    second_approved_by: UUID | None
    second_approved_at: datetime | None
    placed_at: datetime | None
    notify_due_at: datetime | None
    notified_at: datetime | None
    explanation_due_at: datetime | None
    explanation_received_at: datetime | None
    decision_due_at: datetime | None
    decided_at: datetime | None
    decision: HoldDecision | None
    decided_by: UUID | None
    decision_reason: str | None
    decision_notify_due_at: datetime | None
    decision_notified_at: datetime | None
    reference_date: datetime | None
    ncrp_reported_at: datetime | None
    ncrp_ack_ref: str | None
    auto_release_at: datetime | None
    max_expiry_at: datetime | None
    released_at: datetime | None
    release_reason: str | None
    lea_instruction_id: UUID | None
    next_deadline_at: datetime | None
    next_deadline_kind: str | None
    retention_until: date | None
    version: int
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class HoldEventRecord:
    """Append-only SOP hold timeline event."""

    id: UUID
    tenant_id: UUID
    hold_id: UUID
    from_state: str | None
    to_state: str
    event: str
    actor_type: ActorType
    actor_id: str
    effective_at: datetime
    recorded_at: datetime
    details: dict[str, Any]


@dataclass(frozen=True, slots=True)
class NoticeRecord:
    """Rendered encrypted notice record (decrypted when returned to authorized reader)."""

    id: UUID
    tenant_id: UUID
    customer_id: UUID
    hold_id: UUID | None
    decision_id: UUID | None
    template_id: str
    template_version: str
    template_sha256: str
    language: str
    channel: NoticeChannel
    body: str
    due_at: datetime
    sent_at: datetime | None
    delivery_status: NoticeDeliveryStatus
    created_at: datetime


@dataclass(frozen=True, slots=True)
class SopBreachRecord:
    """Recorded RBI SOP SLA / compliance breach."""

    id: UUID
    tenant_id: UUID
    hold_id: UUID | None
    kind: SopBreachKind
    due_at: datetime
    detected_at: datetime
    lag_seconds: int
    details: dict[str, Any]
    resolved_at: datetime | None


@dataclass(frozen=True, slots=True)
class SopMisReport:
    """Centralized SOP MIS counters & paise aggregates for a tenant."""

    tenant_id: UUID
    as_of: datetime
    proposed_count: int
    pending_second_approval_count: int
    active_amount_holds_count: int
    active_amount_held_paise: int
    active_account_holds_count: int
    under_review_count: int
    continued_reported_count: int
    lea_directed_count: int
    released_count: int
    auto_released_count: int
    open_breaches_count: int


@dataclass(frozen=True, slots=True)
class ProposeHoldCmd:
    """Input command to propose a temporary debit hold."""

    actor: HoldActor
    account_id: UUID
    scope: HoldScope
    amount_paise: int | None
    basis: HoldBasis
    linked_txn_refs: tuple[str, ...]
    reason_codes: tuple[str, ...]
    justification: str | None
    case_id: UUID | None
    at: datetime


@dataclass(frozen=True, slots=True)
class ApproveHoldCmd:
    """Command for first or second approval of a proposed hold."""

    actor: HoldActor
    hold_id: UUID
    expected_version: int
    at: datetime


@dataclass(frozen=True, slots=True)
class RejectHoldCmd:
    """Command to reject a proposed hold."""

    actor: HoldActor
    hold_id: UUID
    reason: str
    expected_version: int
    at: datetime


@dataclass(frozen=True, slots=True)
class RecordExplanationCmd:
    """Command to record a customer explanation for an active hold."""

    actor: HoldActor
    hold_id: UUID
    channel: ExplanationChannel
    text: str
    document_refs: tuple[str, ...]
    at: datetime


@dataclass(frozen=True, slots=True)
class DecideHoldCmd:
    """Command to take a formal SOP decision on a hold."""

    actor: HoldActor
    hold_id: UUID
    decision: HoldDecision
    reason: str
    expected_version: int
    released_genuine: bool
    ncrp_ack_ref: str | None
    at: datetime


@dataclass(frozen=True, slots=True)
class ApplyLeaInstructionCmd:
    """Command to record and enforce an LEA / competent-authority direction."""

    actor: HoldActor
    hold_id: UUID
    authority: str
    reference_no: str
    instruction: LeaInstructionType
    valid_until: datetime | None
    document_ref: str | None
    at: datetime


class HoldsRepository(Protocol):
    """Repository port for RBI SOP holds, notices, breaches, and MIS."""

    async def propose_hold(self, cmd: ProposeHoldCmd) -> HoldRecord:
        """Create a PROPOSED hold after validating SOP eligibility and balance cap."""
        ...

    async def approve_hold(self, cmd: ApproveHoldCmd) -> tuple[HoldRecord, list[NoticeRecord]]:
        """First approval (`PROPOSED -> ACTIVE` or `PENDING_SECOND_APPROVAL`)."""
        ...

    async def second_approve_hold(self, cmd: ApproveHoldCmd) -> tuple[HoldRecord, list[NoticeRecord]]:
        """Second distinct Compliance Officer approval for ACCOUNT-level holds."""
        ...

    async def reject_hold(self, cmd: RejectHoldCmd) -> HoldRecord:
        """Reject a hold proposal (`PROPOSED | PENDING_SECOND_APPROVAL -> REJECTED_PROPOSAL`)."""
        ...

    async def record_explanation(self, cmd: RecordExplanationCmd) -> tuple[HoldRecord, bool]:
        """Record encrypted explanation (`late=True` if after day-20 window) and move to UNDER_REVIEW."""
        ...

    async def decide_hold(self, cmd: DecideHoldCmd) -> tuple[HoldRecord, list[NoticeRecord]]:
        """Record formal SOP decision, deadlines, NCRP draft/signal, and queue decision notice."""
        ...

    async def apply_lea_instruction(
        self, cmd: ApplyLeaInstructionCmd
    ) -> tuple[HoldRecord, list[NoticeRecord]]:
        """Record LEA instruction and suspend SOP timers or release immediately."""
        ...

    async def get_hold(self, *, tenant_id: UUID, hold_id: UUID) -> HoldRecord | None:
        """Fetch hold by ID scoped to tenant."""
        ...

    async def list_holds(
        self,
        *,
        tenant_id: UUID,
        state: HoldState | None,
        limit: int,
        cursor: str | None,
    ) -> Page[HoldRecord]:
        """List holds with HMAC-signed keyset pagination."""
        ...

    async def get_hold_timeline(self, *, tenant_id: UUID, hold_id: UUID) -> list[HoldEventRecord]:
        """Fetch chronological hold events for a tenant hold (`404` if hold missing)."""
        ...

    async def list_customer_notices(self, *, tenant_id: UUID, customer_ref: str) -> list[NoticeRecord]:
        """List decrypted in-app/customer notices for a customer reference."""
        ...

    async def mark_notice_delivered(self, *, tenant_id: UUID, notice_id: UUID, at: datetime) -> None:
        """Mark simulated notice sent/delivered and stamp hold notification timestamp."""
        ...

    async def sweep_due_holds(self, *, now: datetime, limit: int = 100) -> int:
        """Advance overdue holds across banks using `effective_at = deadline` and record breaches."""
        ...

    async def check_str_compliance(
        self,
        *,
        tenant_id: UUID,
        hold_id: UUID | None = None,
        case_id: UUID | None = None,
        at: datetime,
    ) -> bool:
        """Check whether an established mule has a READY/FILED STR, else insert STR_MISSING breach."""
        ...

    async def get_sop_mis(self, *, tenant_id: UUID, as_of: datetime) -> SopMisReport:
        """Compute live centralised SOP MIS summary from `holds` and `sop_breaches`."""
        ...

    async def list_sop_breaches(
        self, *, tenant_id: UUID, limit: int, cursor: str | None
    ) -> Page[SopBreachRecord]:
        """List tenant SOP compliance breaches with signed keyset pagination."""
        ...
