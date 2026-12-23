"""Complaints, golden-hour trace, recommendations, and account neighbourhood graph REST endpoints."""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import AwareDatetime

from prahari.adapters.db.repositories.trace_repo import PostgresTraceRepository
from prahari.api.idempotency import run_idempotent
from prahari.api.schemas.trace import (
    AcceptRecommendationOut,
    AccountNeighbourhoodOut,
    CreateComplaintOut,
    CreateComplaintRequest,
    GraphEdgeOut,
    GraphNodeOut,
    RejectRecommendationRequest,
    TraceListOut,
    TraceOut,
    TraceRecommendationOut,
    TraceRecommendationsListOut,
)
from prahari.api.security import get_clock, get_db_engine, get_key_provider, require
from prahari.api.v1.deps_b6 import actor_from_principal
from prahari.application.trace.service import FileComplaintInput, TraceService
from prahari.domain.authz import Permission, Principal
from prahari.domain.enums import TraceStatus
from prahari.ports.trace import TraceActor, TraceRecommendationRecord, TraceRecord, TraceRepository

router = APIRouter(prefix="/v1", tags=["trace"])


def get_trace_repo(request: Request) -> TraceRepository:
    repo: TraceRepository | None = getattr(request.app.state, "trace_repo", None)
    if repo is None:
        new_repo = PostgresTraceRepository(
            get_db_engine(request),
            keyring=get_key_provider(request).get_pii_keyring(),
        )
        request.app.state.trace_repo = new_repo
        return new_repo
    return repo


def _svc(request: Request) -> TraceService:
    return TraceService(repo=get_trace_repo(request), clock=get_clock(request))


def _actor(request: Request, principal: Principal) -> TraceActor:
    actor_type, actor_id = actor_from_principal(principal)
    return TraceActor(
        tenant_id=principal.tenant_id,
        actor_type=actor_type,
        actor_id=actor_id,
        user_id=principal.user_id,
        request_id=getattr(request.state, "request_id", None),
    )


def _rec_out(r: TraceRecommendationRecord) -> TraceRecommendationOut:
    return TraceRecommendationOut(
        id=r.id,
        trace_id=r.trace_id,
        account_id=r.account_id,
        hop=r.hop,
        tainted_paise=r.tainted_paise,
        recoverable_paise=r.recoverable_paise,
        first_arrival_at=r.first_arrival_at,
        rank=r.rank,
        status=r.status,
        hold_id=r.hold_id,
        created_at=r.created_at,
    )


@router.post("/complaints", response_model=CreateComplaintOut, status_code=202)
async def file_complaint(
    request: Request,
    payload: CreateComplaintRequest,
    principal: Annotated[Principal, Depends(require(Permission.COMPLAINTS_WRITE))],
) -> Response:
    svc = _svc(request)
    actor = _actor(request, principal)

    async def _exec() -> dict[str, Any]:
        comp, tr = await svc.file_complaint(
            actor=actor,
            payload=FileComplaintInput(
                complaint_ref=payload.complaint_ref,
                customer_ref=payload.customer_ref,
                reported_at=payload.reported_at,
                txn_rrns=tuple(payload.txn_rrns),
                total_amount_paise=payload.total_amount_paise,
                narrative=payload.narrative,
                strategy=payload.strategy,
            ),
        )
        return CreateComplaintOut(
            complaint_id=comp.id,
            trace_id=tr.id,
            status=tr.status,
        ).model_dump(mode="json")

    return await run_idempotent(
        request=request,
        principal=principal,
        body_dict=payload.model_dump(mode="json"),
        status_code=202,
        handler=_exec,
    )


def _trace_out(tr: TraceRecord) -> TraceOut:
    return TraceOut(
        id=tr.id,
        complaint_id=tr.complaint_id,
        strategy=tr.strategy,
        status=tr.status,
        started_at=tr.started_at,
        finished_at=tr.finished_at,
        truncated=tr.truncated,
        total_seed_paise=tr.total_seed_paise,
        total_recoverable_paise=tr.total_recoverable_paise,
        total_exited_paise=tr.total_exited_paise,
        total_untraceable_paise=tr.total_untraceable_paise,
        summary=tr.summary,
    )


@router.get("/traces", response_model=TraceListOut)
async def list_traces(
    request: Request,
    principal: Annotated[Principal, Depends(require(Permission.TRACES_READ))],
    status: Annotated[TraceStatus | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> TraceListOut:
    items = await _svc(request).list_traces(
        tenant_id=principal.tenant_id,
        status=status,
        limit=limit,
    )
    return TraceListOut(items=[_trace_out(t) for t in items])


@router.get("/traces/{trace_id}", response_model=TraceOut)
async def get_trace(
    request: Request,
    trace_id: UUID,
    principal: Annotated[Principal, Depends(require(Permission.TRACES_READ))],
) -> TraceOut:
    tr = await _svc(request).get_trace(tenant_id=principal.tenant_id, trace_id=trace_id)
    return _trace_out(tr)


@router.get("/traces/{trace_id}/recommendations", response_model=TraceRecommendationsListOut)
async def list_recommendations(
    request: Request,
    trace_id: UUID,
    principal: Annotated[Principal, Depends(require(Permission.TRACES_READ))],
) -> TraceRecommendationsListOut:
    recs = await _svc(request).list_recommendations(tenant_id=principal.tenant_id, trace_id=trace_id)
    return TraceRecommendationsListOut(trace_id=trace_id, items=[_rec_out(r) for r in recs])


@router.post("/trace-recommendations/{rec_id}:accept", response_model=AcceptRecommendationOut)
async def accept_recommendation(
    request: Request,
    rec_id: UUID,
    principal: Annotated[Principal, Depends(require(Permission.TRACES_ACT))],
) -> Response:
    svc = _svc(request)
    actor = _actor(request, principal)

    async def _exec() -> dict[str, Any]:
        rec, hold_id = await svc.accept_recommendation(actor=actor, rec_id=rec_id)
        return AcceptRecommendationOut(
            recommendation_id=rec.id,
            status=rec.status,
            hold_id=hold_id,
        ).model_dump(mode="json")

    return await run_idempotent(
        request=request,
        principal=principal,
        body_dict={"rec_id": str(rec_id), "action": "accept"},
        status_code=200,
        handler=_exec,
    )


@router.post("/trace-recommendations/{rec_id}:reject", response_model=TraceRecommendationOut)
async def reject_recommendation(
    request: Request,
    rec_id: UUID,
    payload: RejectRecommendationRequest,
    principal: Annotated[Principal, Depends(require(Permission.TRACES_ACT))],
) -> Response:
    svc = _svc(request)
    actor = _actor(request, principal)

    async def _exec() -> dict[str, Any]:
        rec = await svc.reject_recommendation(actor=actor, rec_id=rec_id, reason=payload.reason)
        return _rec_out(rec).model_dump(mode="json")

    return await run_idempotent(
        request=request,
        principal=principal,
        body_dict=payload.model_dump(mode="json"),
        status_code=200,
        handler=_exec,
    )


@router.get("/graph/accounts/{account_id}/neighbourhood", response_model=AccountNeighbourhoodOut)
async def get_account_neighbourhood(
    request: Request,
    account_id: UUID,
    principal: Annotated[Principal, Depends(require(Permission.GRAPH_READ))],
    hops: Annotated[int, Query(ge=1, le=3)] = 2,
    since: Annotated[AwareDatetime | None, Query()] = None,
) -> AccountNeighbourhoodOut:
    g = await _svc(request).get_neighbourhood(
        tenant_id=principal.tenant_id,
        account_id=account_id,
        hops=hops,
        since=since,
    )
    return AccountNeighbourhoodOut(
        root_account_id=g.root_account_id,
        hops=g.hops,
        nodes=[
            GraphNodeOut(
                id=n.id,
                account_id=n.account_id,
                bank_code=n.bank_code,
                is_root=n.is_root,
                is_external=n.is_external,
            )
            for n in g.nodes
        ],
        edges=[
            GraphEdgeOut(
                txn_id=e.txn_id,
                source=e.source,
                target=e.target,
                amount_paise=e.amount_paise,
                rail=e.rail,
                direction=e.direction,
                rrn=e.rrn,
                occurred_at=e.occurred_at,
            )
            for e in g.edges
        ],
        truncated=g.truncated,
    )
