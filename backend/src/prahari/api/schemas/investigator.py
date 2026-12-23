"""Pydantic v2 DTOs for Phase B12 investigator bundles, drafts, STR/NCRP reports, and audit."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from prahari.api.schemas.bounded import EvidenceId
from prahari.domain.enums import (
    ActorType,
    DraftKind,
    DraftStatus,
    Language,
    NcrpReportStatus,
    StrReportStatus,
)


class EvidenceItemOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evidence_id: str
    kind: str
    summary: str
    data: dict[str, Any]


class EvidenceBundleOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: UUID
    case_number: str
    generated_at: datetime
    items: list[EvidenceItemOut]


class DraftClaimIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=3, max_length=2000)
    evidence_ids: list[EvidenceId] = Field(min_length=1, max_length=50)


class DraftContentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claims: list[DraftClaimIn] = Field(min_length=1, max_length=100)
    body: str = Field(min_length=5, max_length=20000)


class CreateDraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: DraftKind
    language: Language = Language.EN
    model: str = Field(min_length=1, max_length=128)
    prompt_version: str = Field(min_length=1, max_length=64)
    content: DraftContentIn


class GenerateDraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: DraftKind = DraftKind.CASE_NARRATIVE
    language: Language = Language.EN
    question: str | None = Field(default=None, min_length=3, max_length=1000)


class ReviewDraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    comment: str | None = Field(default=None, max_length=1024)


class AiDraftOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    case_id: UUID
    kind: DraftKind
    language: Language
    content: dict[str, Any]
    model: str
    prompt_version: str
    status: DraftStatus
    created_by: str
    reviewed_by: UUID | None = None
    reviewed_at: datetime | None = None
    review_comment: str | None = None
    created_at: datetime


class AiDraftListOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AiDraftOut]


class CreateStrRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: UUID
    summary: str | None = Field(default=None, max_length=4000)


class StrReportOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    case_id: UUID
    status: StrReportStatus
    payload: dict[str, Any]
    created_by: UUID
    approved_by: UUID | None = None
    filed_at: datetime | None = None
    created_at: datetime


class StrReportListOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[StrReportOut]


class CreateNcrpRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ack_ref: str | None = Field(default=None, max_length=128)


class NcrpReportOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    hold_id: UUID
    status: NcrpReportStatus
    payload: dict[str, Any]
    submitted_at: datetime | None = None
    created_at: datetime


class NcrpReportListOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[NcrpReportOut]


class AuditLogItemOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    seq: int
    occurred_at: datetime
    actor_type: ActorType
    actor_id: str
    action: str
    entity_type: str
    entity_id: str
    request_id: str | None = None
    payload: dict[str, Any]
    prev_hash: str
    hash: str


class AuditListOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AuditLogItemOut]


class AuditVerifyOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ok: bool
    checked_count: int
    broken_at_seq: int | None = None
    reason: str | None = None
    next_from_seq: int | None = None
