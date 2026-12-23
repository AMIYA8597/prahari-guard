"""Alerts, investigation cases, and account mule profile REST endpoints."""

from __future__ import annotations

from dataclasses import asdict
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response

from prahari.adapters.db.repositories.cases_repo import PostgresCasesRepository
from prahari.adapters.db.repositories.dashboard_repo import PostgresDashboardRepository
from prahari.api.idempotency import run_idempotent
from prahari.api.schemas.cases import (
    AccountDirectoryOut,
    AccountListOut,
    AddCaseNoteRequest,
    AlertListOut,
    AlertOut,
    AssignCaseRequest,
    CaseDetailOut,
    CaseEventOut,
    CaseListOut,
    CaseNoteOut,
    CaseOut,
    CloseCaseRequest,
    CreateCaseRequest,
    DashboardSummaryOut,
    DismissAlertRequest,
    MuleProfileOut,
)
from prahari.api.security import (
    get_clock,
    get_db_engine,
    get_key_provider,
    require,
)
from prahari.api.v1.deps_b6 import actor_from_principal
from prahari.application.cases.service import CaseManagementService, CreateCaseInput
from prahari.domain.authz import Permission, Principal
from prahari.domain.enums import AlertStatus, CaseStatus
from prahari.ports.cases import AlertRecord, CaseActor, CaseRecord, CasesRepository
from prahari.ports.dashboard import DashboardRepository, DashboardSection
from prahari.settings import Settings

router = APIRouter(prefix="/v1", tags=["cases"])


def get_cases_repo(request: Request) -> CasesRepository:
    repo: CasesRepository | None = getattr(request.app.state, "cases_repo", None)
    if repo is None:
        kp = get_key_provider(request)
        repo = PostgresCasesRepository(
            get_db_engine(request),
            cursor_signing_key=kp.get_cursor_signing_key(),
            keyring=kp.get_pii_keyring(),
        )
        request.app.state.cases_repo = repo
    return repo


def get_dashboard_repo(request: Request) -> DashboardRepository:
    repo: DashboardRepository | None = getattr(request.app.state, "dashboard_repo", None)
    if repo is None:
        repo = PostgresDashboardRepository(get_db_engine(request))
        request.app.state.dashboard_repo = repo
    return repo


def _svc(request: Request) -> CaseManagementService:
    return CaseManagementService(repo=get_cases_repo(request), clock=get_clock(request))


def _case_actor(request: Request, principal: Principal) -> CaseActor:
    actor_type, actor_id = actor_from_principal(principal)
    return CaseActor(
        tenant_id=principal.tenant_id,
        actor_type=actor_type,
        actor_id=actor_id,
        user_id=principal.user_id,
        request_id=getattr(request.state, "request_id", None),
    )


def _alert_out(a: AlertRecord) -> AlertOut:
    return AlertOut(
        id=a.id,
        kind=a.kind,
        severity=a.severity,
        subject_account_id=a.subject_account_id,
        decision_id=a.decision_id,
        score=a.score,
        reason_codes=list(a.reason_codes),
        dedupe_key=a.dedupe_key,
        status=a.status,
        case_id=a.case_id,
        created_at=a.created_at,
    )


def _case_out(c: CaseRecord, *, str_check: bool | None = None) -> CaseOut:
    return CaseOut(
        id=c.id,
        case_number=c.case_number,
        kind=c.kind,
        status=c.status,
        priority=c.priority,
        assignee_user_id=c.assignee_user_id,
        subject_account_id=c.subject_account_id,
        opened_at=c.opened_at,
        sla_due_at=c.sla_due_at,
        closed_at=c.closed_at,
        closure_reason=c.closure_reason,
        version=c.version,
        str_missing_check_scheduled=str_check,
    )


@router.get("/alerts", response_model=AlertListOut)
async def list_alerts(
    request: Request,
    principal: Annotated[Principal, Depends(require(Permission.ALERTS_READ))],
    status: Annotated[AlertStatus | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: Annotated[str | None, Query()] = None,
) -> AlertListOut:
    page = await _svc(request).list_alerts(
        tenant_id=principal.tenant_id,
        status=status,
        limit=limit,
        cursor=cursor,
    )
    return AlertListOut(
        items=[_alert_out(a) for a in page.items],
        next_cursor=page.next_cursor,
        has_more=page.has_more,
    )


@router.get("/alerts/{alert_id}", response_model=AlertOut)
async def get_alert(
    request: Request,
    alert_id: UUID,
    principal: Annotated[Principal, Depends(require(Permission.ALERTS_READ))],
) -> AlertOut:
    rec = await _svc(request).get_alert(tenant_id=principal.tenant_id, alert_id=alert_id)
    return _alert_out(rec)


@router.post("/alerts/{alert_id}:dismiss", response_model=AlertOut)
async def dismiss_alert(
    request: Request,
    alert_id: UUID,
    payload: DismissAlertRequest,
    principal: Annotated[Principal, Depends(require(Permission.CASES_WRITE))],
) -> Response:
    svc = _svc(request)
    actor = _case_actor(request, principal)

    async def _exec() -> dict[str, Any]:
        rec = await svc.dismiss_alert(actor=actor, alert_id=alert_id, reason=payload.reason)
        return _alert_out(rec).model_dump(mode="json")

    return await run_idempotent(
        request=request,
        principal=principal,
        body_dict=payload.model_dump(mode="json"),
        status_code=200,
        handler=_exec,
    )


@router.get("/cases", response_model=CaseListOut)
async def list_cases(
    request: Request,
    principal: Annotated[Principal, Depends(require(Permission.CASES_READ))],
    status: Annotated[CaseStatus | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: Annotated[str | None, Query()] = None,
) -> CaseListOut:
    page = await _svc(request).list_cases(
        tenant_id=principal.tenant_id,
        status=status,
        limit=limit,
        cursor=cursor,
    )
    return CaseListOut(
        items=[_case_out(c) for c in page.items],
        next_cursor=page.next_cursor,
        has_more=page.has_more,
    )


@router.post("/cases", response_model=CaseOut, status_code=201)
async def create_case(
    request: Request,
    payload: CreateCaseRequest,
    principal: Annotated[Principal, Depends(require(Permission.CASES_WRITE))],
) -> Response:
    svc = _svc(request)
    actor = _case_actor(request, principal)

    async def _exec() -> dict[str, Any]:
        rec = await svc.create_case(
            actor=actor,
            payload=CreateCaseInput(
                kind=payload.kind,
                priority=payload.priority,
                subject_account_id=payload.subject_account_id,
                alert_id=payload.alert_id,
                initial_note=payload.initial_note,
            ),
        )
        return _case_out(rec).model_dump(mode="json")

    return await run_idempotent(
        request=request,
        principal=principal,
        body_dict=payload.model_dump(mode="json"),
        status_code=201,
        handler=_exec,
    )


@router.get("/cases/{case_id}", response_model=CaseDetailOut)
async def get_case(
    request: Request,
    case_id: UUID,
    principal: Annotated[Principal, Depends(require(Permission.CASES_READ))],
) -> CaseDetailOut:
    c, alerts, notes, timeline = await _svc(request).get_case_detail(
        tenant_id=principal.tenant_id,
        case_id=case_id,
    )
    return CaseDetailOut(
        case=_case_out(c),
        alerts=[_alert_out(a) for a in alerts],
        notes=[
            CaseNoteOut(id=n.id, author_user_id=n.author_user_id, body=n.body, created_at=n.created_at)
            for n in notes
        ],
        timeline=[
            CaseEventOut(
                id=e.id,
                event=e.event,
                actor_type=e.actor_type,
                actor_id=e.actor_id,
                at=e.at,
                details=e.details,
            )
            for e in timeline
        ],
    )


@router.post("/cases/{case_id}:assign", response_model=CaseOut)
async def assign_case(
    request: Request,
    case_id: UUID,
    payload: AssignCaseRequest,
    principal: Annotated[Principal, Depends(require(Permission.CASES_ASSIGN))],
) -> Response:
    svc = _svc(request)
    actor = _case_actor(request, principal)

    async def _exec() -> dict[str, Any]:
        rec = await svc.assign_case(
            actor=actor,
            case_id=case_id,
            assignee_user_id=payload.assignee_user_id,
            version=payload.version,
        )
        return _case_out(rec).model_dump(mode="json")

    return await run_idempotent(
        request=request,
        principal=principal,
        body_dict=payload.model_dump(mode="json"),
        status_code=200,
        handler=_exec,
    )


@router.post("/cases/{case_id}/notes", response_model=CaseNoteOut, status_code=201)
async def add_case_note(
    request: Request,
    case_id: UUID,
    payload: AddCaseNoteRequest,
    principal: Annotated[Principal, Depends(require(Permission.CASES_WRITE))],
) -> Response:
    svc = _svc(request)
    actor = _case_actor(request, principal)

    async def _exec() -> dict[str, Any]:
        note = await svc.add_note(actor=actor, case_id=case_id, body=payload.body)
        return CaseNoteOut(
            id=note.id,
            author_user_id=note.author_user_id,
            body=note.body,
            created_at=note.created_at,
        ).model_dump(mode="json")

    return await run_idempotent(
        request=request,
        principal=principal,
        body_dict=payload.model_dump(mode="json"),
        status_code=201,
        handler=_exec,
    )


@router.post("/cases/{case_id}:close", response_model=CaseOut)
async def close_case(
    request: Request,
    case_id: UUID,
    payload: CloseCaseRequest,
    principal: Annotated[Principal, Depends(require(Permission.CASES_WRITE))],
) -> Response:
    svc = _svc(request)
    actor = _case_actor(request, principal)

    async def _exec() -> dict[str, Any]:
        rec, str_sched = await svc.close_case(
            actor=actor,
            case_id=case_id,
            status=payload.status,
            reason=payload.reason,
            version=payload.version,
        )
        return _case_out(rec, str_check=str_sched).model_dump(mode="json")

    return await run_idempotent(
        request=request,
        principal=principal,
        body_dict=payload.model_dump(mode="json"),
        status_code=200,
        handler=_exec,
    )


@router.get("/accounts/{account_id}/mule-profile", response_model=MuleProfileOut)
async def get_mule_profile(
    request: Request,
    account_id: UUID,
    principal: Annotated[Principal, Depends(require(Permission.CASES_READ))],
) -> MuleProfileOut:
    prof = await _svc(request).get_mule_profile(tenant_id=principal.tenant_id, account_id=account_id)
    f = prof.features
    return MuleProfileOut(
        account_id=prof.account_id,
        as_of=prof.as_of,
        score=prof.score,
        model=prof.model,
        top_reasons=list(prof.top_reasons),
        account_age_days=f.account_age_days,
        credits_24h_count=f.credits_24h_count,
        credits_24h_paise=f.credits_24h_paise,
        distinct_payers_24h=f.distinct_payers_24h,
        distinct_payer_banks_24h=f.distinct_payer_banks_24h,
        pass_through_ratio_1h=f.pass_through_ratio_1h,
        median_dwell_minutes=f.median_dwell_minutes,
        credits_30d_paise=f.credits_30d_paise,
        declared_ratio_30d=f.declared_ratio_30d,
        dormant_reactivated=f.dormant_reactivated,
        new_device_before_burst=f.new_device_before_burst,
    )


@router.get("/accounts", response_model=AccountListOut)
async def list_accounts(
    request: Request,
    principal: Annotated[Principal, Depends(require(Permission.CASES_READ))],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: Annotated[str | None, Query()] = None,
) -> AccountListOut:
    page = await _svc(request).list_accounts(tenant_id=principal.tenant_id, limit=limit, cursor=cursor)
    return AccountListOut(
        items=[
            AccountDirectoryOut(
                id=a.id,
                ifsc=a.ifsc,
                account_type=a.account_type,
                status=a.status,
                opened_at=a.opened_at,
                balance_paise=a.balance_paise,
                mule_score=a.mule_score,
                mule_model=a.mule_model,
                top_reasons=list(a.top_reasons),
            )
            for a in page.items
        ],
        next_cursor=page.next_cursor,
        has_more=page.has_more,
    )


@router.get("/dashboard/summary", response_model=DashboardSummaryOut)
async def get_dashboard_summary(
    request: Request,
    # require() with no permission still enforces the privileged-role MFA (aal2) gate;
    # sections are filtered per permission below.
    principal: Annotated[Principal, Depends(require())],
) -> DashboardSummaryOut:
    settings: Settings = request.app.state.settings
    tid = principal.tenant_id
    can_alerts = principal.has_permission(Permission.ALERTS_READ, env=settings.ENV)
    can_cases = principal.has_permission(Permission.CASES_READ, env=settings.ENV)
    can_holds = principal.has_permission(Permission.HOLDS_READ, env=settings.ENV)
    can_payments = principal.has_permission(Permission.PAYMENTS_READ, env=settings.ENV)
    can_traces = principal.has_permission(Permission.TRACES_READ, env=settings.ENV)

    sections = frozenset(
        section
        for section, allowed in (
            (DashboardSection.ALERTS, can_alerts),
            (DashboardSection.CASES, can_cases),
            (DashboardSection.HOLDS, can_holds),
            (DashboardSection.PAYMENTS, can_payments),
            (DashboardSection.TRACES, can_traces),
        )
        if allowed
    )
    counts = await get_dashboard_repo(request).summarize(tenant_id=tid, sections=sections)
    return DashboardSummaryOut(**asdict(counts))
