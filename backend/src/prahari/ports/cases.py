"""Ports and persistence records for mule monitoring, alerts, and investigation cases."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from prahari.core.pagination import Page
from prahari.domain.enums import (
    ActorType,
    AlertKind,
    AlertSeverity,
    AlertStatus,
    CaseKind,
    CaseStatus,
)
from prahari.domain.features.schema import MuleFeatureVector
from prahari.domain.scoring import ModelScoreResult


@dataclass(frozen=True, slots=True)
class MuleProfileRecord:
    """Persisted `mule_features` and `mule_scores` snapshot for an account."""

    tenant_id: UUID
    account_id: UUID
    as_of: datetime
    features: MuleFeatureVector
    score: float
    model: str
    top_reasons: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class AlertRecord:
    """Persisted `prahari.alerts` row."""

    id: UUID
    tenant_id: UUID
    kind: AlertKind
    severity: AlertSeverity
    subject_account_id: UUID | None
    decision_id: UUID | None
    score: float | None
    reason_codes: tuple[str, ...]
    dedupe_key: str
    status: AlertStatus
    case_id: UUID | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class CaseRecord:
    """Persisted `prahari.cases` row with optimistic-locking `version`."""

    id: UUID
    tenant_id: UUID
    case_number: str
    kind: CaseKind
    status: CaseStatus
    priority: int
    assignee_user_id: UUID | None
    subject_account_id: UUID | None
    opened_at: datetime
    sla_due_at: datetime
    closed_at: datetime | None
    closure_reason: str | None
    version: int


@dataclass(frozen=True, slots=True)
class CaseNoteRecord:
    """Analyst investigation note inside a case."""

    id: UUID
    tenant_id: UUID
    case_id: UUID
    author_user_id: UUID
    body: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class CaseEventRecord:
    """Append-only case timeline event."""

    id: UUID
    tenant_id: UUID
    case_id: UUID
    event: str
    actor_type: ActorType
    actor_id: str
    at: datetime
    details: dict[str, Any]


@dataclass(frozen=True, slots=True)
class UpsertMuleEvalCmd:
    """Persist mule features/score and optionally raise/update alert & linked case."""

    tenant_id: UUID
    account_id: UUID
    features: MuleFeatureVector
    score_result: ModelScoreResult
    evaluated_at: datetime


@dataclass(frozen=True, slots=True)
class CaseActor:
    """Tenant + actor context for mutating case/alert commands."""

    tenant_id: UUID
    actor_type: ActorType
    actor_id: str
    user_id: UUID | None
    request_id: str | None = None


@dataclass(frozen=True, slots=True)
class CloseCaseCmd:
    """Command bundle to close a case atomically with optimistic lock."""

    actor: CaseActor
    case_id: UUID
    closure_status: CaseStatus
    closure_reason: str
    expected_version: int
    at: datetime


@dataclass(frozen=True, slots=True)
class CreateCaseCmd:
    """Command bundle to create an analyst case manually or from an alert."""

    actor: CaseActor
    kind: CaseKind
    priority: int
    subject_account_id: UUID | None
    alert_id: UUID | None
    initial_note: str | None
    at: datetime


@dataclass(frozen=True, slots=True)
class AccountDirectoryRecord:
    """Pseudonymous tenant account directory row with optional latest mule risk score."""

    tenant_id: UUID
    id: UUID
    ifsc: str
    account_type: str
    status: str
    opened_at: datetime
    balance_paise: int
    mule_score: float | None = None
    mule_model: str | None = None
    top_reasons: tuple[str, ...] = ()


class CasesRepository(Protocol):
    """Repository port for alerts, cases, notes, events, and mule profiles."""

    async def upsert_mule_evaluation(self, cmd: UpsertMuleEvalCmd) -> MuleProfileRecord:
        """Persist `mule_features` + `mule_scores` and upsert deduplicated alert/case if triggered."""
        ...

    async def get_mule_profile(
        self,
        *,
        tenant_id: UUID,
        account_id: UUID,
    ) -> MuleProfileRecord | None:
        """Fetch account's stored mule profile (`404` if missing or cross-tenant)."""
        ...

    async def list_accounts(
        self,
        *,
        tenant_id: UUID,
        limit: int,
        cursor: str | None,
    ) -> Page[AccountDirectoryRecord]:
        """List pseudonymous accounts in `tenant_id` with optional mule score summary."""
        ...

    async def list_alerts(
        self,
        *,
        tenant_id: UUID,
        status: AlertStatus | None,
        limit: int,
        cursor: str | None,
    ) -> Page[AlertRecord]:
        """List tenant alerts with signed keyset pagination."""
        ...

    async def get_alert(
        self,
        *,
        tenant_id: UUID,
        alert_id: UUID,
    ) -> AlertRecord | None:
        """Fetch single alert inside `tenant_id` (`404` if missing or cross-tenant)."""
        ...

    async def create_case(self, cmd: CreateCaseCmd) -> CaseRecord:
        """Create a new investigation case atomically with event, optional alert link, and audit log."""
        ...

    async def dismiss_alert(
        self,
        *,
        actor: CaseActor,
        alert_id: UUID,
        reason: str,
        at: datetime,
    ) -> AlertRecord:
        """Mark alert DISMISSED with audit log entry."""
        ...

    async def list_cases(
        self,
        *,
        tenant_id: UUID,
        status: CaseStatus | None,
        limit: int,
        cursor: str | None,
    ) -> Page[CaseRecord]:
        """List tenant cases with signed keyset pagination."""
        ...

    async def get_case_detail(
        self,
        *,
        tenant_id: UUID,
        case_id: UUID,
    ) -> tuple[CaseRecord, list[AlertRecord], list[CaseNoteRecord], list[CaseEventRecord]] | None:
        """Load case with linked alerts, notes, and timeline events."""
        ...

    async def assign_case(
        self,
        *,
        actor: CaseActor,
        case_id: UUID,
        assignee_user_id: UUID,
        expected_version: int,
        at: datetime,
    ) -> CaseRecord:
        """Assign case to user with optimistic version locking."""
        ...

    async def add_case_note(
        self,
        *,
        actor: CaseActor,
        case_id: UUID,
        body: str,
        at: datetime,
    ) -> CaseNoteRecord:
        """Append analyst note and case timeline event."""
        ...

    async def close_case(self, cmd: CloseCaseCmd) -> tuple[CaseRecord, bool]:
        """Close case atomically, checking linked STR draft for confirmed mules."""
        ...
