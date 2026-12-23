"""Ports and DTO records for Phase B12 investigator bundles, drafts, STR/NCRP reports, and audit."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from prahari.domain.audit import VerifyAuditResult
from prahari.domain.enums import (
    ActorType,
    DraftKind,
    DraftStatus,
    Language,
    NcrpReportStatus,
    StrReportStatus,
)
from prahari.domain.investigator import DraftClaim, EvidenceItem


@dataclass(frozen=True, slots=True)
class InvestigatorActor:
    """Tenant + principal context for investigator, reporting, and audit operations."""

    tenant_id: UUID
    tenant_code: str
    actor_type: ActorType
    actor_id: str
    user_id: UUID | None
    request_id: str | None = None


@dataclass(frozen=True, slots=True)
class EvidenceBundle:
    """Deterministic case evidence bundle with canonical `EV:<KIND>:<id>` entries."""

    case_id: UUID
    tenant_id: UUID
    case_number: str
    generated_at: datetime
    items: tuple[EvidenceItem, ...]


@dataclass(frozen=True, slots=True)
class CreateDraftCmd:
    """Command to validate & persist a grounded AI draft."""

    actor: InvestigatorActor
    case_id: UUID
    kind: DraftKind
    language: Language
    model: str
    prompt_version: str
    body: str
    claims: tuple[DraftClaim, ...]
    now: datetime


@dataclass(frozen=True, slots=True)
class AiDraftRecord:
    """Persisted `prahari.ai_drafts` row."""

    id: UUID
    tenant_id: UUID
    case_id: UUID
    kind: DraftKind
    language: Language
    content: dict[str, Any]
    model: str
    prompt_version: str
    status: DraftStatus
    created_by: str
    reviewed_by: UUID | None
    reviewed_at: datetime | None
    review_comment: str | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class StrReportRecord:
    """Persisted `prahari.str_reports` row."""

    id: UUID
    tenant_id: UUID
    case_id: UUID
    status: StrReportStatus
    payload: dict[str, Any]
    created_by: UUID
    approved_by: UUID | None
    filed_at: datetime | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class NcrpReportRecord:
    """Persisted `prahari.ncrp_reports` row."""

    id: UUID
    tenant_id: UUID
    hold_id: UUID
    payload: dict[str, Any]
    status: NcrpReportStatus
    submitted_at: datetime | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class AuditLogRecord:
    """Persisted `prahari.audit_log` row."""

    id: int
    tenant_id: UUID | None
    seq: int
    occurred_at: datetime
    actor_type: ActorType
    actor_id: str
    action: str
    entity_type: str
    entity_id: str
    request_id: str | None
    payload: dict[str, Any]
    prev_hash: bytes
    hash: bytes


class InvestigatorRepository(Protocol):
    """Repository port for case evidence bundles, AI drafts, STR/NCRP reports, and audit verification."""

    async def get_evidence_bundle(
        self,
        *,
        tenant_id: UUID,
        case_id: UUID,
        now: datetime,
    ) -> EvidenceBundle | None:
        """Assemble evidence bundle for `case_id` inside `tenant_id`, or None if not found."""
        ...

    async def create_draft(self, cmd: CreateDraftCmd) -> AiDraftRecord:
        """Validate draft claims against live bundle evidence IDs and persist DRAFT row."""
        ...

    async def list_drafts(
        self,
        *,
        tenant_id: UUID,
        case_id: UUID,
    ) -> list[AiDraftRecord] | None:
        """List AI drafts for `case_id` in `tenant_id`, or None if case does not exist."""
        ...

    async def review_draft(
        self,
        *,
        actor: InvestigatorActor,
        draft_id: UUID,
        approve: bool,
        comment: str | None,
        now: datetime,
    ) -> AiDraftRecord:
        """Approve or reject a `DRAFT` AI draft inside `actor.tenant_id`."""
        ...

    async def create_str_report(
        self,
        *,
        actor: InvestigatorActor,
        case_id: UUID,
        summary: str | None,
        now: datetime,
    ) -> StrReportRecord:
        """Create a DRAFT STR report for `case_id` using linked evidence."""
        ...

    async def approve_str_report(
        self,
        *,
        actor: InvestigatorActor,
        report_id: UUID,
        now: datetime,
    ) -> StrReportRecord:
        """Approve STR report (`DRAFT -> READY`) enforcing distinct maker-checker user."""
        ...

    async def get_str_report(
        self,
        *,
        tenant_id: UUID,
        report_id: UUID,
    ) -> StrReportRecord | None:
        """Fetch STR report in `tenant_id`, or None if missing."""
        ...

    async def list_str_reports(
        self,
        *,
        tenant_id: UUID,
        limit: int,
    ) -> list[StrReportRecord]:
        """List STR draft/ready reports inside `tenant_id` ordered by created_at DESC."""
        ...

    async def create_ncrp_report(
        self,
        *,
        actor: InvestigatorActor,
        hold_id: UUID,
        ack_ref: str | None,
        now: datetime,
    ) -> NcrpReportRecord:
        """Create an NCRP report for an active/continued hold inside `actor.tenant_id`."""
        ...

    async def get_ncrp_report(
        self,
        *,
        tenant_id: UUID,
        report_id: UUID,
    ) -> NcrpReportRecord | None:
        """Fetch NCRP report in `tenant_id`, or None if missing."""
        ...

    async def list_ncrp_reports(
        self,
        *,
        tenant_id: UUID,
        limit: int,
    ) -> list[NcrpReportRecord]:
        """List NCRP reports inside `tenant_id` ordered by created_at DESC."""
        ...

    async def list_audit_log(
        self,
        *,
        tenant_id: UUID,
        entity_type: str | None,
        entity_id: str | None,
        limit: int,
    ) -> list[AuditLogRecord]:
        """List immutable audit log rows inside `tenant_id` ordered by seq DESC."""
        ...

    async def verify_audit(
        self, *, tenant_id: UUID | None, from_seq: int = 1, limit: int = 5000
    ) -> VerifyAuditResult:
        """Walk ordered `audit_log` rows and verify the entire SHA-256 hash chain."""
        ...
