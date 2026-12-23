"""Application orchestration for investigator evidence bundles, drafts, STR/NCRP, and audit."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from prahari.application.investigator.generator import synthesize_grounded_draft
from prahari.core.clock import Clock
from prahari.core.errors import ForbiddenError, NotFoundError
from prahari.domain.audit import VerifyAuditResult
from prahari.domain.enums import DraftKind, Language
from prahari.domain.investigator import DraftClaim
from prahari.ports.investigator import (
    AiDraftRecord,
    AuditLogRecord,
    CreateDraftCmd,
    EvidenceBundle,
    InvestigatorActor,
    InvestigatorRepository,
    NcrpReportRecord,
    StrReportRecord,
)


@dataclass(frozen=True, slots=True)
class CreateDraftInput:
    """Application input for creating an investigator AI draft."""

    kind: DraftKind
    language: Language
    model: str
    prompt_version: str
    body: str
    claims: tuple[DraftClaim, ...]


class InvestigatorService:
    """Use-case service for case evidence, human-in-the-loop drafts, STR/NCRP exports, and audit."""

    def __init__(self, *, repo: InvestigatorRepository, clock: Clock) -> None:
        self.repo = repo
        self.clock = clock

    async def get_evidence_bundle(
        self,
        *,
        tenant_id: UUID,
        case_id: UUID,
    ) -> EvidenceBundle:
        bundle = await self.repo.get_evidence_bundle(
            tenant_id=tenant_id,
            case_id=case_id,
            now=self.clock.now(),
        )
        if bundle is None:
            msg = "Case not found"
            raise NotFoundError(msg)
        return bundle

    async def create_draft(
        self,
        *,
        actor: InvestigatorActor,
        case_id: UUID,
        payload: CreateDraftInput,
    ) -> AiDraftRecord:
        return await self.repo.create_draft(
            CreateDraftCmd(
                actor=actor,
                case_id=case_id,
                kind=payload.kind,
                language=payload.language,
                model=payload.model,
                prompt_version=payload.prompt_version,
                body=payload.body,
                claims=payload.claims,
                now=self.clock.now(),
            )
        )

    async def list_drafts(self, *, tenant_id: UUID, case_id: UUID) -> list[AiDraftRecord]:
        drafts = await self.repo.list_drafts(tenant_id=tenant_id, case_id=case_id)
        if drafts is None:
            msg = "Case not found"
            raise NotFoundError(msg)
        return drafts

    async def generate_draft(
        self,
        *,
        actor: InvestigatorActor,
        case_id: UUID,
        kind: DraftKind,
        language: Language,
        question: str | None = None,
    ) -> AiDraftRecord:
        bundle = await self.get_evidence_bundle(tenant_id=actor.tenant_id, case_id=case_id)
        generated = await synthesize_grounded_draft(
            bundle=bundle,
            kind=kind,
            language=language,
            question=question,
            actor_id=actor.actor_id,
        )
        return await self.repo.create_draft(
            CreateDraftCmd(
                actor=actor,
                case_id=case_id,
                kind=generated.kind,
                language=generated.language,
                model=generated.model,
                prompt_version=generated.prompt_version,
                body=generated.body,
                claims=generated.claims,
                now=self.clock.now(),
            )
        )

    async def review_draft(
        self,
        *,
        actor: InvestigatorActor,
        draft_id: UUID,
        approve: bool,
        comment: str | None = None,
    ) -> AiDraftRecord:
        if actor.user_id is None:
            msg = "Draft approval/rejection requires a human user principal"
            raise ForbiddenError(msg)
        return await self.repo.review_draft(
            actor=actor,
            draft_id=draft_id,
            approve=approve,
            comment=comment,
            now=self.clock.now(),
        )

    async def create_str_report(
        self,
        *,
        actor: InvestigatorActor,
        case_id: UUID,
        summary: str | None = None,
    ) -> StrReportRecord:
        if actor.user_id is None:
            msg = "STR report creation requires a human user principal"
            raise ForbiddenError(msg)
        return await self.repo.create_str_report(
            actor=actor,
            case_id=case_id,
            summary=summary,
            now=self.clock.now(),
        )

    async def approve_str_report(
        self,
        *,
        actor: InvestigatorActor,
        report_id: UUID,
    ) -> StrReportRecord:
        if actor.user_id is None:
            msg = "STR approval requires a human user principal"
            raise ForbiddenError(msg)
        return await self.repo.approve_str_report(
            actor=actor,
            report_id=report_id,
            now=self.clock.now(),
        )

    async def get_str_export(self, *, tenant_id: UUID, report_id: UUID) -> StrReportRecord:
        rep = await self.repo.get_str_report(tenant_id=tenant_id, report_id=report_id)
        if rep is None:
            msg = "STR report not found"
            raise NotFoundError(msg)
        return rep

    async def list_str_reports(self, *, tenant_id: UUID, limit: int = 50) -> list[StrReportRecord]:
        return await self.repo.list_str_reports(tenant_id=tenant_id, limit=limit)

    async def create_ncrp_report(
        self,
        *,
        actor: InvestigatorActor,
        hold_id: UUID,
        ack_ref: str | None = None,
    ) -> NcrpReportRecord:
        return await self.repo.create_ncrp_report(
            actor=actor,
            hold_id=hold_id,
            ack_ref=ack_ref,
            now=self.clock.now(),
        )

    async def get_ncrp_export(self, *, tenant_id: UUID, report_id: UUID) -> NcrpReportRecord:
        rep = await self.repo.get_ncrp_report(tenant_id=tenant_id, report_id=report_id)
        if rep is None:
            msg = "NCRP report not found"
            raise NotFoundError(msg)
        return rep

    async def list_ncrp_reports(self, *, tenant_id: UUID, limit: int = 50) -> list[NcrpReportRecord]:
        return await self.repo.list_ncrp_reports(tenant_id=tenant_id, limit=limit)

    async def list_audit_log(
        self,
        *,
        tenant_id: UUID,
        entity_type: str | None = None,
        entity_id: str | None = None,
        limit: int = 100,
    ) -> list[AuditLogRecord]:
        return await self.repo.list_audit_log(
            tenant_id=tenant_id,
            entity_type=entity_type,
            entity_id=entity_id,
            limit=limit,
        )

    async def verify_audit(
        self, *, tenant_id: UUID | None, from_seq: int = 1, limit: int = 5000
    ) -> VerifyAuditResult:
        return await self.repo.verify_audit(tenant_id=tenant_id, from_seq=from_seq, limit=limit)
