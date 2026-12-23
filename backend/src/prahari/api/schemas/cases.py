"""Pydantic v2 DTOs for Phase B8 alerts, cases, notes, and account mule profiles."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from prahari.domain.enums import (
    ActorType,
    AlertKind,
    AlertSeverity,
    AlertStatus,
    CaseKind,
    CaseStatus,
)


class DismissAlertRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=3, max_length=512)


class AssignCaseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    assignee_user_id: UUID
    version: int = Field(ge=1)


class AddCaseNoteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    body: str = Field(min_length=1, max_length=4000)


class CloseCaseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: CaseStatus
    reason: str = Field(min_length=5, max_length=1000)
    version: int = Field(ge=1)


class CreateCaseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: CaseKind = CaseKind.MULE_SUSPECT
    priority: int = Field(default=3, ge=1, le=4)
    subject_account_id: UUID | None = None
    alert_id: UUID | None = None
    initial_note: str | None = Field(default=None, min_length=1, max_length=4000)


class AlertOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    kind: AlertKind
    severity: AlertSeverity
    subject_account_id: UUID | None = None
    decision_id: UUID | None = None
    score: float | None = None
    reason_codes: list[str]
    dedupe_key: str
    status: AlertStatus
    case_id: UUID | None = None
    created_at: datetime


class AlertListOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AlertOut]
    next_cursor: str | None = None
    has_more: bool


class CaseOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    case_number: str
    kind: CaseKind
    status: CaseStatus
    priority: int
    assignee_user_id: UUID | None = None
    subject_account_id: UUID | None = None
    opened_at: datetime
    sla_due_at: datetime
    closed_at: datetime | None = None
    closure_reason: str | None = None
    version: int
    str_missing_check_scheduled: bool | None = None


class CaseListOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[CaseOut]
    next_cursor: str | None = None
    has_more: bool


class CaseNoteOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    author_user_id: UUID
    body: str
    created_at: datetime


class CaseEventOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    event: str
    actor_type: ActorType
    actor_id: str
    at: datetime
    details: dict[str, Any]


class CaseDetailOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case: CaseOut
    alerts: list[AlertOut]
    notes: list[CaseNoteOut]
    timeline: list[CaseEventOut]


class MuleProfileOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_id: UUID
    as_of: datetime
    score: float
    model: str
    top_reasons: list[str]
    account_age_days: int
    credits_24h_count: int
    credits_24h_paise: int
    distinct_payers_24h: int
    distinct_payer_banks_24h: int
    pass_through_ratio_1h: float | None = None
    median_dwell_minutes: float | None = None
    credits_30d_paise: int
    declared_ratio_30d: float | None = None
    dormant_reactivated: bool
    new_device_before_burst: bool


class AccountDirectoryOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    ifsc: str
    account_type: str
    status: str
    opened_at: datetime
    balance_paise: int
    mule_score: float | None = None
    mule_model: str | None = None
    top_reasons: list[str]


class AccountListOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AccountDirectoryOut]
    next_cursor: str | None = None
    has_more: bool


class DashboardSummaryOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    open_alerts: int
    open_cases: int
    proposed_holds: int
    approved_holds: int
    review_decisions: int
    active_traces: int
    quarantined_evidence: int
    # Where the counts came from: "live" / "demo" (Postgres, by tenants.demo_mode) or
    # "in_memory" (test/E2E repositories). Computed per request, never a constant (R1).
    mode: Literal["live", "demo", "in_memory"]
