"""Investigator evidence, human-approved AI drafts, STR/NCRP reports, and audit endpoints."""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response

from prahari.adapters.db.repositories.investigator_repo import PostgresInvestigatorRepository
from prahari.api.idempotency import run_idempotent
from prahari.api.schemas.investigator import (
    AiDraftListOut,
    AiDraftOut,
    AuditListOut,
    AuditLogItemOut,
    AuditVerifyOut,
    CreateDraftRequest,
    CreateNcrpRequest,
    CreateStrRequest,
    EvidenceBundleOut,
    EvidenceItemOut,
    GenerateDraftRequest,
    NcrpReportListOut,
    NcrpReportOut,
    ReviewDraftRequest,
    StrReportListOut,
    StrReportOut,
)
from prahari.api.security import get_clock, get_db_engine, get_key_provider, require
from prahari.api.v1.deps_b6 import actor_from_principal
from prahari.application.investigator.service import CreateDraftInput, InvestigatorService
from prahari.domain.authz import Permission, Principal
from prahari.domain.investigator import DraftClaim
from prahari.ports.investigator import (
    AiDraftRecord,
    InvestigatorActor,
    InvestigatorRepository,
    NcrpReportRecord,
    StrReportRecord,
)

router = APIRouter(prefix="/v1", tags=["investigator"])


def get_investigator_repo(request: Request) -> InvestigatorRepository:
    repo: InvestigatorRepository | None = getattr(request.app.state, "investigator_repo", None)
    if repo is None:
        new_repo = PostgresInvestigatorRepository(
            get_db_engine(request), keyring=get_key_provider(request).get_pii_keyring()
        )
        request.app.state.investigator_repo = new_repo
        return new_repo
    return repo


def _svc(request: Request) -> InvestigatorService:
    return InvestigatorService(repo=get_investigator_repo(request), clock=get_clock(request))


def _actor(request: Request, principal: Principal) -> InvestigatorActor:
    actor_type, actor_id = actor_from_principal(principal)
    return InvestigatorActor(
        tenant_id=principal.tenant_id,
        tenant_code=principal.tenant_code,
        actor_type=actor_type,
        actor_id=actor_id,
        user_id=principal.user_id,
        request_id=getattr(request.state, "request_id", None),
    )


def _draft_out(d: AiDraftRecord) -> AiDraftOut:
    return AiDraftOut(
        id=d.id,
        case_id=d.case_id,
        kind=d.kind,
        language=d.language,
        content=d.content,
        model=d.model,
        prompt_version=d.prompt_version,
        status=d.status,
        created_by=d.created_by,
        reviewed_by=d.reviewed_by,
        reviewed_at=d.reviewed_at,
        review_comment=d.review_comment,
        created_at=d.created_at,
    )


def _str_out(r: StrReportRecord) -> StrReportOut:
    return StrReportOut(
        id=r.id,
        case_id=r.case_id,
        status=r.status,
        payload=r.payload,
        created_by=r.created_by,
        approved_by=r.approved_by,
        filed_at=r.filed_at,
        created_at=r.created_at,
    )


def _ncrp_out(r: NcrpReportRecord) -> NcrpReportOut:
    return NcrpReportOut(
        id=r.id,
        hold_id=r.hold_id,
        status=r.status,
        payload=r.payload,
        submitted_at=r.submitted_at,
        created_at=r.created_at,
    )


@router.get("/investigator/cases/{case_id}/evidence-bundle", response_model=EvidenceBundleOut)
async def get_evidence_bundle(
    request: Request,
    case_id: UUID,
    principal: Annotated[Principal, Depends(require(Permission.INVESTIGATOR_READ_EVIDENCE))],
) -> EvidenceBundleOut:
    b = await _svc(request).get_evidence_bundle(tenant_id=principal.tenant_id, case_id=case_id)
    return EvidenceBundleOut(
        case_id=b.case_id,
        case_number=b.case_number,
        generated_at=b.generated_at,
        items=[
            EvidenceItemOut(
                evidence_id=i.evidence_id,
                kind=i.kind,
                summary=i.summary,
                data=i.data,
            )
            for i in b.items
        ],
    )


@router.get("/investigator/cases/{case_id}/drafts", response_model=AiDraftListOut)
async def list_drafts(
    request: Request,
    case_id: UUID,
    principal: Annotated[Principal, Depends(require(Permission.INVESTIGATOR_READ_EVIDENCE))],
) -> AiDraftListOut:
    items = await _svc(request).list_drafts(tenant_id=principal.tenant_id, case_id=case_id)
    return AiDraftListOut(items=[_draft_out(d) for d in items])


@router.post("/investigator/cases/{case_id}/drafts:generate", response_model=AiDraftOut, status_code=201)
async def generate_draft(
    request: Request,
    case_id: UUID,
    principal: Annotated[Principal, Depends(require(Permission.INVESTIGATOR_WRITE_DRAFT))],
    payload: GenerateDraftRequest | None = None,
) -> Response:
    svc = _svc(request)
    actor = _actor(request, principal)
    req = payload or GenerateDraftRequest()

    async def _exec() -> dict[str, Any]:
        rec = await svc.generate_draft(
            actor=actor,
            case_id=case_id,
            kind=req.kind,
            language=req.language,
            question=req.question,
        )
        return _draft_out(rec).model_dump(mode="json")

    return await run_idempotent(
        request=request,
        principal=principal,
        body_dict=req.model_dump(mode="json"),
        status_code=201,
        handler=_exec,
    )


@router.post("/investigator/cases/{case_id}/drafts", response_model=AiDraftOut, status_code=201)
async def create_draft(
    request: Request,
    case_id: UUID,
    payload: CreateDraftRequest,
    principal: Annotated[Principal, Depends(require(Permission.INVESTIGATOR_WRITE_DRAFT))],
) -> Response:
    svc = _svc(request)
    actor = _actor(request, principal)

    async def _exec() -> dict[str, Any]:
        rec = await svc.create_draft(
            actor=actor,
            case_id=case_id,
            payload=CreateDraftInput(
                kind=payload.kind,
                language=payload.language,
                model=payload.model,
                prompt_version=payload.prompt_version,
                body=payload.content.body,
                claims=tuple(
                    DraftClaim(text=c.text, evidence_ids=tuple(c.evidence_ids))
                    for c in payload.content.claims
                ),
            ),
        )
        return _draft_out(rec).model_dump(mode="json")

    return await run_idempotent(
        request=request,
        principal=principal,
        body_dict=payload.model_dump(mode="json"),
        status_code=201,
        handler=_exec,
    )


@router.post("/investigator/drafts/{draft_id}:approve", response_model=AiDraftOut)
async def approve_draft(
    request: Request,
    draft_id: UUID,
    principal: Annotated[Principal, Depends(require(Permission.INVESTIGATOR_REVIEW_DRAFT))],
    payload: ReviewDraftRequest | None = None,
) -> Response:
    svc = _svc(request)
    actor = _actor(request, principal)
    body = payload.model_dump(mode="json") if payload is not None else {"approve": True}

    async def _exec() -> dict[str, Any]:
        rec = await svc.review_draft(
            actor=actor,
            draft_id=draft_id,
            approve=True,
            comment=payload.comment if payload else None,
        )
        return _draft_out(rec).model_dump(mode="json")

    return await run_idempotent(
        request=request,
        principal=principal,
        body_dict=body,
        status_code=200,
        handler=_exec,
    )


@router.post("/investigator/drafts/{draft_id}:reject", response_model=AiDraftOut)
async def reject_draft(
    request: Request,
    draft_id: UUID,
    principal: Annotated[Principal, Depends(require(Permission.INVESTIGATOR_REVIEW_DRAFT))],
    payload: ReviewDraftRequest | None = None,
) -> Response:
    svc = _svc(request)
    actor = _actor(request, principal)
    body = payload.model_dump(mode="json") if payload is not None else {"approve": False}

    async def _exec() -> dict[str, Any]:
        rec = await svc.review_draft(
            actor=actor,
            draft_id=draft_id,
            approve=False,
            comment=payload.comment if payload else None,
        )
        return _draft_out(rec).model_dump(mode="json")

    return await run_idempotent(
        request=request,
        principal=principal,
        body_dict=body,
        status_code=200,
        handler=_exec,
    )


@router.get("/reports/str", response_model=StrReportListOut)
async def list_str_reports(
    request: Request,
    principal: Annotated[Principal, Depends(require(Permission.REPORTS_READ))],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> StrReportListOut:
    rows = await _svc(request).list_str_reports(tenant_id=principal.tenant_id, limit=limit)
    return StrReportListOut(items=[_str_out(r) for r in rows])


@router.post("/reports/str", response_model=StrReportOut, status_code=201)
async def create_str_report(
    request: Request,
    payload: CreateStrRequest,
    principal: Annotated[Principal, Depends(require(Permission.REPORTS_EXPORT_STR))],
) -> Response:
    svc = _svc(request)
    actor = _actor(request, principal)

    async def _exec() -> dict[str, Any]:
        rec = await svc.create_str_report(
            actor=actor,
            case_id=payload.case_id,
            summary=payload.summary,
        )
        return _str_out(rec).model_dump(mode="json")

    return await run_idempotent(
        request=request,
        principal=principal,
        body_dict=payload.model_dump(mode="json"),
        status_code=201,
        handler=_exec,
    )


@router.post("/reports/str/{report_id}:approve", response_model=StrReportOut)
async def approve_str_report(
    request: Request,
    report_id: UUID,
    principal: Annotated[Principal, Depends(require(Permission.REPORTS_EXPORT_STR))],
) -> Response:
    svc = _svc(request)
    actor = _actor(request, principal)

    async def _exec() -> dict[str, Any]:
        rec = await svc.approve_str_report(actor=actor, report_id=report_id)
        return _str_out(rec).model_dump(mode="json")

    return await run_idempotent(
        request=request,
        principal=principal,
        body_dict={"report_id": str(report_id), "action": "approve"},
        status_code=200,
        handler=_exec,
    )


@router.get("/reports/str/{report_id}/export", response_model=StrReportOut)
async def export_str_report(
    request: Request,
    report_id: UUID,
    principal: Annotated[Principal, Depends(require(Permission.REPORTS_EXPORT_STR))],
) -> StrReportOut:
    rec = await _svc(request).get_str_export(tenant_id=principal.tenant_id, report_id=report_id)
    return _str_out(rec)


@router.get("/reports/ncrp", response_model=NcrpReportListOut)
async def list_ncrp_reports(
    request: Request,
    principal: Annotated[Principal, Depends(require(Permission.REPORTS_READ))],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> NcrpReportListOut:
    rows = await _svc(request).list_ncrp_reports(tenant_id=principal.tenant_id, limit=limit)
    return NcrpReportListOut(items=[_ncrp_out(r) for r in rows])


@router.post("/reports/ncrp/{hold_id}", response_model=NcrpReportOut, status_code=201)
async def create_ncrp_report(
    request: Request,
    hold_id: UUID,
    principal: Annotated[Principal, Depends(require(Permission.REPORTS_EXPORT_NCRP))],
    payload: CreateNcrpRequest | None = None,
) -> Response:
    svc = _svc(request)
    actor = _actor(request, principal)
    body = payload.model_dump(mode="json") if payload is not None else {"hold_id": str(hold_id)}

    async def _exec() -> dict[str, Any]:
        rec = await svc.create_ncrp_report(
            actor=actor,
            hold_id=hold_id,
            ack_ref=payload.ack_ref if payload else None,
        )
        return _ncrp_out(rec).model_dump(mode="json")

    return await run_idempotent(
        request=request,
        principal=principal,
        body_dict=body,
        status_code=201,
        handler=_exec,
    )


@router.get("/reports/ncrp/{report_id}/export", response_model=NcrpReportOut)
async def export_ncrp_report(
    request: Request,
    report_id: UUID,
    principal: Annotated[Principal, Depends(require(Permission.REPORTS_EXPORT_NCRP))],
) -> NcrpReportOut:
    rec = await _svc(request).get_ncrp_export(tenant_id=principal.tenant_id, report_id=report_id)
    return _ncrp_out(rec)


@router.get("/audit", response_model=AuditListOut)
async def list_audit(
    request: Request,
    principal: Annotated[Principal, Depends(require(Permission.AUDIT_READ))],
    entity_type: Annotated[str | None, Query(max_length=64)] = None,
    entity_id: Annotated[str | None, Query(max_length=128)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> AuditListOut:
    rows = await _svc(request).list_audit_log(
        tenant_id=principal.tenant_id,
        entity_type=entity_type,
        entity_id=entity_id,
        limit=limit,
    )
    return AuditListOut(
        items=[
            AuditLogItemOut(
                seq=r.seq,
                occurred_at=r.occurred_at,
                actor_type=r.actor_type,
                actor_id=r.actor_id,
                action=r.action,
                entity_type=r.entity_type,
                entity_id=r.entity_id,
                request_id=r.request_id,
                payload=r.payload,
                prev_hash=r.prev_hash.hex(),
                hash=r.hash.hex(),
            )
            for r in rows
        ]
    )


@router.post("/audit:verify", response_model=AuditVerifyOut)
async def verify_audit_endpoint(
    request: Request,
    principal: Annotated[Principal, Depends(require(Permission.AUDIT_READ))],
    from_seq: Annotated[int, Query(ge=1, le=2**62)] = 1,
    limit: Annotated[int, Query(ge=1, le=20_000)] = 5_000,
) -> AuditVerifyOut:
    # Bounded per request (R18); clients resume with next_from_seq until it is null.
    res = await _svc(request).verify_audit(tenant_id=principal.tenant_id, from_seq=from_seq, limit=limit)
    return AuditVerifyOut(
        ok=res.ok,
        checked_count=res.checked_count,
        broken_at_seq=res.broken_at_seq,
        reason=res.reason,
        next_from_seq=res.next_from_seq,
    )
