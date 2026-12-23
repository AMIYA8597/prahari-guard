"""Strict Pydantic v2 request/response DTOs for SOP holds, notices, MIS, and breaches."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from prahari.api.schemas.bounded import DocumentRef, ReasonCode, TxnRef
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
    SopBreachKind,
)


class ProposeHoldRequest(BaseModel):
    """POST /v1/holds payload (`extra=forbid`)."""

    model_config = ConfigDict(extra="forbid")

    account_id: UUID
    scope: HoldScope
    amount_paise: int | None = Field(default=None, ge=1, le=1_000_000_000_000)
    basis: HoldBasis
    linked_txn_refs: list[TxnRef] = Field(default_factory=list, max_length=100)
    reason_codes: list[ReasonCode] = Field(min_length=1, max_length=32)
    justification: str | None = Field(default=None, max_length=4000)
    case_id: UUID | None = None


class ApproveHoldRequest(BaseModel):
    """POST /v1/holds/{id}:approve or :second-approve payload."""

    model_config = ConfigDict(extra="forbid")

    version: int = Field(ge=1)


class RejectHoldRequest(BaseModel):
    """POST /v1/holds/{id}:reject payload."""

    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=3, max_length=2000)
    version: int = Field(ge=1)


class RecordExplanationRequest(BaseModel):
    """POST /v1/holds/{id}/explanations payload."""

    model_config = ConfigDict(extra="forbid")

    channel: ExplanationChannel
    text: str = Field(min_length=3, max_length=8000)
    document_refs: list[DocumentRef] = Field(default_factory=list, max_length=50)


class DecideHoldRequest(BaseModel):
    """POST /v1/holds/{id}:decide payload."""

    model_config = ConfigDict(extra="forbid")

    decision: HoldDecision
    reason: str = Field(min_length=3, max_length=4000)
    version: int = Field(ge=1)
    released_genuine: bool = False
    ncrp_ack_ref: str | None = Field(default=None, max_length=64)


class LeaInstructionRequest(BaseModel):
    """POST /v1/holds/{id}/lea-instructions payload."""

    model_config = ConfigDict(extra="forbid")

    authority: str = Field(min_length=2, max_length=200)
    reference_no: str = Field(min_length=2, max_length=120)
    instruction: LeaInstructionType
    valid_until: AwareDatetime | None = None
    document_ref: str | None = Field(default=None, max_length=200)


class NoticeOut(BaseModel):
    """Rendered notice DTO."""

    model_config = ConfigDict(extra="forbid")

    id: UUID
    hold_id: UUID | None
    decision_id: UUID | None
    template_id: str
    template_version: str
    language: str
    channel: NoticeChannel
    body: str
    due_at: datetime
    sent_at: datetime | None
    delivery_status: NoticeDeliveryStatus
    created_at: datetime


class HoldOut(BaseModel):
    """SOP hold state response DTO."""

    model_config = ConfigDict(extra="forbid")

    hold_id: UUID
    id: UUID
    case_id: UUID | None
    account_id: UUID
    scope: HoldScope
    amount_paise: int | None
    effective_amount_paise: int | None
    basis: HoldBasis
    linked_txn_refs: list[str]
    reason_codes: list[str]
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
    decision_notify_due_at: datetime | None
    decision_notified_at: datetime | None
    reference_date: datetime | None
    ncrp_reported_at: datetime | None
    ncrp_ack_ref: str | None
    auto_release_at: datetime | None
    max_expiry_at: datetime | None
    released_at: datetime | None
    release_reason: str | None
    next_deadline_at: datetime | None
    next_deadline_kind: str | None
    retention_until: date | None
    version: int
    notices: list[NoticeOut] = Field(default_factory=list)


class ExplanationResponseOut(BaseModel):
    """Response for explanation intake."""

    model_config = ConfigDict(extra="forbid")

    hold: HoldOut
    late: bool


class HoldEventOut(BaseModel):
    """Timeline entry DTO."""

    model_config = ConfigDict(extra="forbid")

    id: UUID
    from_state: str | None
    to_state: str
    event: str
    actor_type: ActorType
    actor_id: str
    effective_at: datetime
    recorded_at: datetime
    details: dict[str, Any]


class HoldListOut(BaseModel):
    """Paginated holds response."""

    model_config = ConfigDict(extra="forbid")

    items: list[HoldOut]
    next_cursor: str | None
    has_more: bool


class CustomerNoticesOut(BaseModel):
    """Customer in-app notices list."""

    model_config = ConfigDict(extra="forbid")

    customer_ref: str
    notices: list[NoticeOut]


class SopMisOut(BaseModel):
    """Centralized SOP MIS report DTO."""

    model_config = ConfigDict(extra="forbid")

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


class SopBreachOut(BaseModel):
    """Recorded SOP compliance breach DTO."""

    model_config = ConfigDict(extra="forbid")

    id: UUID
    hold_id: UUID | None
    kind: SopBreachKind
    due_at: datetime
    detected_at: datetime
    lag_seconds: int
    details: dict[str, Any]
    resolved_at: datetime | None


class SopBreachListOut(BaseModel):
    """Paginated SOP breaches response."""

    model_config = ConfigDict(extra="forbid")

    items: list[SopBreachOut]
    next_cursor: str | None
    has_more: bool
