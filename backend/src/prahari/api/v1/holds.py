"""FastAPI v1 endpoints for RBI SOP holds, customer notices, MIS, and breaches."""

from __future__ import annotations

import csv
import io
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response

from prahari.adapters.db.repositories.holds_repo import PostgresHoldsRepository
from prahari.api.idempotency import run_idempotent
from prahari.api.schemas.bounded import CustomerRef
from prahari.api.schemas.holds import (
    ApproveHoldRequest,
    CustomerNoticesOut,
    DecideHoldRequest,
    ExplanationResponseOut,
    HoldEventOut,
    HoldListOut,
    HoldOut,
    LeaInstructionRequest,
    NoticeOut,
    ProposeHoldRequest,
    RecordExplanationRequest,
    RejectHoldRequest,
    SopBreachListOut,
    SopBreachOut,
    SopMisOut,
)
from prahari.api.security import get_clock, get_key_provider, require
from prahari.application.holds.service import HoldService, ProposeHoldInput
from prahari.domain.authz import Permission, Principal
from prahari.domain.enums import ActorType, HoldState
from prahari.ports.holds import (
    ApplyLeaInstructionCmd,
    DecideHoldCmd,
    HoldActor,
    HoldRecord,
    HoldsRepository,
    NoticeRecord,
)

router = APIRouter(prefix="/v1", tags=["holds"])


def _holds_repo(request: Request) -> HoldsRepository:
    cached: HoldsRepository | None = getattr(request.app.state, "holds_repo", None)
    if cached is not None:
        return cached
    kp = get_key_provider(request)
    repo = PostgresHoldsRepository(
        engine=request.app.state.db_engine,
        keyring=kp.get_pii_keyring(),
        cursor_signing_key=kp.get_cursor_signing_key(),
    )
    request.app.state.holds_repo = repo
    return repo


def _svc(request: Request) -> HoldService:
    return HoldService(repo=_holds_repo(request), clock=get_clock(request))


def _hold_actor(request: Request, principal: Principal) -> HoldActor:
    actor_type = ActorType.USER if principal.kind == "USER" else ActorType.API_CLIENT
    return HoldActor(
        tenant_id=principal.tenant_id,
        actor_type=actor_type,
        actor_id=principal.principal_id,
        user_id=principal.user_id,
        roles=principal.roles,
        request_id=getattr(request.state, "request_id", None),
    )


def _notice_out(n: NoticeRecord) -> NoticeOut:
    return NoticeOut(
        id=n.id,
        hold_id=n.hold_id,
        decision_id=n.decision_id,
        template_id=n.template_id,
        template_version=n.template_version,
        language=n.language,
        channel=n.channel,
        body=n.body,
        due_at=n.due_at,
        sent_at=n.sent_at,
        delivery_status=n.delivery_status,
        created_at=n.created_at,
    )


def _hold_out(h: HoldRecord, notices: list[NoticeRecord] | None = None) -> HoldOut:
    return HoldOut(
        hold_id=h.id,
        id=h.id,
        case_id=h.case_id,
        account_id=h.account_id,
        scope=h.scope,
        amount_paise=h.amount_paise,
        effective_amount_paise=h.amount_paise,
        basis=h.basis,
        linked_txn_refs=list(h.linked_txn_refs),
        reason_codes=list(h.reason_codes),
        justification=h.justification,
        state=h.state,
        sop_version=h.sop_version,
        proposed_by=h.proposed_by,
        proposed_at=h.proposed_at,
        approved_by=h.approved_by,
        approved_at=h.approved_at,
        second_approved_by=h.second_approved_by,
        second_approved_at=h.second_approved_at,
        placed_at=h.placed_at,
        notify_due_at=h.notify_due_at,
        notified_at=h.notified_at,
        explanation_due_at=h.explanation_due_at,
        explanation_received_at=h.explanation_received_at,
        decision_due_at=h.decision_due_at,
        decided_at=h.decided_at,
        decision=h.decision,
        decision_notify_due_at=h.decision_notify_due_at,
        decision_notified_at=h.decision_notified_at,
        reference_date=h.reference_date,
        ncrp_reported_at=h.ncrp_reported_at,
        ncrp_ack_ref=h.ncrp_ack_ref,
        auto_release_at=h.auto_release_at,
        max_expiry_at=h.max_expiry_at,
        released_at=h.released_at,
        release_reason=h.release_reason,
        next_deadline_at=h.next_deadline_at,
        next_deadline_kind=h.next_deadline_kind,
        retention_until=h.retention_until,
        version=h.version,
        notices=[_notice_out(n) for n in (notices or [])],
    )


@router.post("/holds", response_model=HoldOut, status_code=201)
async def propose_hold(
    request: Request,
    payload: ProposeHoldRequest,
    principal: Annotated[Principal, Depends(require(Permission.HOLDS_PROPOSE))],
) -> Response:
    svc = _svc(request)
    actor = _hold_actor(request, principal)

    async def _exec() -> dict[str, Any]:
        rec = await svc.propose_hold(
            actor=actor,
            body=ProposeHoldInput(
                account_id=payload.account_id,
                scope=payload.scope,
                amount_paise=payload.amount_paise,
                basis=payload.basis,
                linked_txn_refs=tuple(payload.linked_txn_refs),
                reason_codes=tuple(payload.reason_codes),
                justification=payload.justification,
                case_id=payload.case_id,
            ),
        )
        return _hold_out(rec).model_dump(mode="json")

    return await run_idempotent(
        request=request,
        principal=principal,
        body_dict=payload.model_dump(mode="json"),
        status_code=201,
        handler=_exec,
    )


@router.post("/holds/{hold_id}:approve", response_model=HoldOut)
async def approve_hold(
    request: Request,
    hold_id: UUID,
    payload: ApproveHoldRequest,
    principal: Annotated[Principal, Depends(require(Permission.HOLDS_APPROVE))],
) -> Response:
    svc = _svc(request)
    actor = _hold_actor(request, principal)

    async def _exec() -> dict[str, Any]:
        rec, notices = await svc.approve_hold(actor=actor, hold_id=hold_id, version=payload.version)
        return _hold_out(rec, notices).model_dump(mode="json")

    return await run_idempotent(
        request=request,
        principal=principal,
        body_dict=payload.model_dump(mode="json"),
        status_code=200,
        handler=_exec,
    )


@router.post("/holds/{hold_id}:second-approve", response_model=HoldOut)
async def second_approve_hold(
    request: Request,
    hold_id: UUID,
    payload: ApproveHoldRequest,
    principal: Annotated[Principal, Depends(require(Permission.HOLDS_APPROVE))],
) -> Response:
    svc = _svc(request)
    actor = _hold_actor(request, principal)

    async def _exec() -> dict[str, Any]:
        rec, notices = await svc.second_approve_hold(actor=actor, hold_id=hold_id, version=payload.version)
        return _hold_out(rec, notices).model_dump(mode="json")

    return await run_idempotent(
        request=request,
        principal=principal,
        body_dict=payload.model_dump(mode="json"),
        status_code=200,
        handler=_exec,
    )


@router.post("/holds/{hold_id}:reject", response_model=HoldOut)
async def reject_hold(
    request: Request,
    hold_id: UUID,
    payload: RejectHoldRequest,
    principal: Annotated[Principal, Depends(require(Permission.HOLDS_APPROVE))],
) -> Response:
    svc = _svc(request)
    actor = _hold_actor(request, principal)

    async def _exec() -> dict[str, Any]:
        rec = await svc.reject_hold(
            actor=actor, hold_id=hold_id, reason=payload.reason, version=payload.version
        )
        return _hold_out(rec).model_dump(mode="json")

    return await run_idempotent(
        request=request,
        principal=principal,
        body_dict=payload.model_dump(mode="json"),
        status_code=200,
        handler=_exec,
    )


@router.post("/holds/{hold_id}/explanations", response_model=ExplanationResponseOut, status_code=201)
async def record_explanation(
    request: Request,
    hold_id: UUID,
    payload: RecordExplanationRequest,
    principal: Annotated[Principal, Depends(require(Permission.HOLDS_RECORD))],
) -> Response:
    svc = _svc(request)
    actor = _hold_actor(request, principal)

    async def _exec() -> dict[str, Any]:
        rec, is_late = await svc.record_explanation(
            actor=actor,
            hold_id=hold_id,
            channel=payload.channel,
            text=payload.text,
            document_refs=tuple(payload.document_refs),
        )
        return ExplanationResponseOut(hold=_hold_out(rec), late=is_late).model_dump(mode="json")

    return await run_idempotent(
        request=request,
        principal=principal,
        body_dict=payload.model_dump(mode="json"),
        status_code=201,
        handler=_exec,
    )


@router.post("/holds/{hold_id}:decide", response_model=HoldOut)
async def decide_hold(
    request: Request,
    hold_id: UUID,
    payload: DecideHoldRequest,
    principal: Annotated[Principal, Depends(require(Permission.HOLDS_DECIDE))],
) -> Response:
    svc = _svc(request)
    actor = _hold_actor(request, principal)
    cmd = DecideHoldCmd(
        actor=actor,
        hold_id=hold_id,
        decision=payload.decision,
        reason=payload.reason,
        expected_version=payload.version,
        released_genuine=payload.released_genuine,
        ncrp_ack_ref=payload.ncrp_ack_ref,
        at=svc.clock.now(),
    )

    async def _exec() -> dict[str, Any]:
        rec, notices = await svc.decide_hold(cmd)
        return _hold_out(rec, notices).model_dump(mode="json")

    return await run_idempotent(
        request=request,
        principal=principal,
        body_dict=payload.model_dump(mode="json"),
        status_code=200,
        handler=_exec,
    )


@router.post("/holds/{hold_id}/lea-instructions", response_model=HoldOut, status_code=201)
async def apply_lea_instruction(
    request: Request,
    hold_id: UUID,
    payload: LeaInstructionRequest,
    principal: Annotated[Principal, Depends(require(Permission.HOLDS_RECORD))],
) -> Response:
    svc = _svc(request)
    actor = _hold_actor(request, principal)
    cmd = ApplyLeaInstructionCmd(
        actor=actor,
        hold_id=hold_id,
        authority=payload.authority,
        reference_no=payload.reference_no,
        instruction=payload.instruction,
        valid_until=payload.valid_until,
        document_ref=payload.document_ref,
        at=svc.clock.now(),
    )

    async def _exec() -> dict[str, Any]:
        rec, notices = await svc.apply_lea_instruction(cmd)
        return _hold_out(rec, notices).model_dump(mode="json")

    return await run_idempotent(
        request=request,
        principal=principal,
        body_dict=payload.model_dump(mode="json"),
        status_code=201,
        handler=_exec,
    )


@router.get("/holds", response_model=HoldListOut)
async def list_holds(
    request: Request,
    principal: Annotated[Principal, Depends(require(Permission.HOLDS_READ))],
    state: HoldState | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: str | None = None,
) -> HoldListOut:
    page = await _svc(request).list_holds(
        tenant_id=principal.tenant_id, state=state, limit=limit, cursor=cursor
    )
    return HoldListOut(
        items=[_hold_out(h) for h in page.items],
        next_cursor=page.next_cursor,
        has_more=page.has_more,
    )


@router.get("/holds/{hold_id}", response_model=HoldOut)
async def get_hold(
    request: Request,
    hold_id: UUID,
    principal: Annotated[Principal, Depends(require(Permission.HOLDS_READ))],
) -> HoldOut:
    return _hold_out(await _svc(request).get_hold(tenant_id=principal.tenant_id, hold_id=hold_id))


@router.get("/holds/{hold_id}/timeline", response_model=list[HoldEventOut])
async def get_hold_timeline(
    request: Request,
    hold_id: UUID,
    principal: Annotated[Principal, Depends(require(Permission.HOLDS_READ))],
) -> list[HoldEventOut]:
    events = await _svc(request).get_timeline(tenant_id=principal.tenant_id, hold_id=hold_id)
    return [
        HoldEventOut(
            id=e.id,
            from_state=e.from_state,
            to_state=e.to_state,
            event=e.event,
            actor_type=e.actor_type,
            actor_id=e.actor_id,
            effective_at=e.effective_at,
            recorded_at=e.recorded_at,
            details=e.details,
        )
        for e in events
    ]


@router.get("/customers/{customer_ref}/notices", response_model=CustomerNoticesOut)
async def list_customer_notices(
    request: Request,
    customer_ref: CustomerRef,
    principal: Annotated[Principal, Depends(require(Permission.PAYMENTS_CUSTOMER))],
) -> CustomerNoticesOut:
    notices = await _svc(request).list_customer_notices(
        tenant_id=principal.tenant_id, customer_ref=customer_ref
    )
    return CustomerNoticesOut(customer_ref=customer_ref, notices=[_notice_out(n) for n in notices])


def _sanitize_csv_cell(val: Any) -> Any:
    """Neutralize spreadsheet formula injection on exported CSV string cells."""
    if not isinstance(val, str):
        return val
    if val and val[0] in ("=", "+", "-", "@", "\t", "\r"):
        return f"'{val}"
    return val


@router.get("/reports/sop-mis", response_model=SopMisOut)
async def get_sop_mis(
    request: Request,
    principal: Annotated[Principal, Depends(require(Permission.REPORTS_READ))],
    export_format: Annotated[str, Query(alias="format", pattern="^(json|csv)$")] = "json",
) -> Any:
    mis = await _svc(request).get_sop_mis(tenant_id=principal.tenant_id)
    out = SopMisOut(
        tenant_id=mis.tenant_id,
        as_of=mis.as_of,
        proposed_count=mis.proposed_count,
        pending_second_approval_count=mis.pending_second_approval_count,
        active_amount_holds_count=mis.active_amount_holds_count,
        active_amount_held_paise=mis.active_amount_held_paise,
        active_account_holds_count=mis.active_account_holds_count,
        under_review_count=mis.under_review_count,
        continued_reported_count=mis.continued_reported_count,
        lea_directed_count=mis.lea_directed_count,
        released_count=mis.released_count,
        auto_released_count=mis.auto_released_count,
        open_breaches_count=mis.open_breaches_count,
    )
    if export_format == "csv":
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=list(SopMisOut.model_fields.keys()))
        writer.writeheader()
        row_dict = {k: _sanitize_csv_cell(v) for k, v in out.model_dump(mode="json").items()}
        writer.writerow(row_dict)
        return Response(
            content=buf.getvalue(),
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="sop-mis.csv"'},
        )
    return out


@router.get("/reports/sop-breaches", response_model=SopBreachListOut)
async def list_sop_breaches(
    request: Request,
    principal: Annotated[Principal, Depends(require(Permission.REPORTS_READ))],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: str | None = None,
    export_format: Annotated[str, Query(alias="format", pattern="^(json|csv)$")] = "json",
) -> Any:
    page = await _svc(request).list_sop_breaches(tenant_id=principal.tenant_id, limit=limit, cursor=cursor)
    if export_format == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["id", "hold_id", "kind", "due_at", "detected_at", "lag_seconds", "resolved_at"])
        for b in page.items:
            writer.writerow(
                [
                    _sanitize_csv_cell(str(b.id)),
                    _sanitize_csv_cell(str(b.hold_id) if b.hold_id else ""),
                    _sanitize_csv_cell(b.kind.value),
                    _sanitize_csv_cell(b.due_at.isoformat()),
                    _sanitize_csv_cell(b.detected_at.isoformat()),
                    b.lag_seconds,
                    _sanitize_csv_cell(b.resolved_at.isoformat() if b.resolved_at else ""),
                ]
            )
        return Response(
            content=buf.getvalue(),
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="sop-breaches.csv"'},
        )
    return SopBreachListOut(
        items=[
            SopBreachOut(
                id=b.id,
                hold_id=b.hold_id,
                kind=b.kind,
                due_at=b.due_at,
                detected_at=b.detected_at,
                lag_seconds=b.lag_seconds,
                details=b.details,
                resolved_at=b.resolved_at,
            )
            for b in page.items
        ],
        next_cursor=page.next_cursor,
        has_more=page.has_more,
    )
