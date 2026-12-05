"""Consortium hub REST endpoints: signal sharing, batch lookup, and DSU cluster exploration."""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response

from prahari.adapters.db.repositories.consortium_repo import PostgresConsortiumRepository
from prahari.api.idempotency import run_idempotent
from prahari.api.schemas.consortium import (
    ClusterDetailOut,
    ClustersListOut,
    ClusterSummaryOut,
    ConsortiumIdentifierOut,
    ConsortiumLookupItemOut,
    ConsortiumLookupOut,
    ConsortiumLookupRequest,
    ShareSignalOut,
    ShareSignalRequest,
)
from prahari.api.security import get_clock, get_db_engine, require
from prahari.api.v1.deps_b6 import actor_from_principal
from prahari.application.consortium.service import (
    ConsortiumService,
    ShareLinkInput,
    ShareSignalInput,
    parse_net_id_hex,
)
from prahari.domain.authz import Permission, Principal
from prahari.domain.enums import ClusterRiskLevel
from prahari.ports.consortium import (
    ConsortiumActor,
    ConsortiumClusterSummary,
    ConsortiumIdentifierView,
    ConsortiumRepository,
)
from prahari.settings import Settings

router = APIRouter(prefix="/v1/consortium", tags=["consortium"])


def get_consortium_repo(request: Request) -> ConsortiumRepository:
    repo: ConsortiumRepository | None = getattr(request.app.state, "consortium_repo", None)
    if repo is None:
        new_repo = PostgresConsortiumRepository(get_db_engine(request))
        request.app.state.consortium_repo = new_repo
        return new_repo
    return repo


def _svc(request: Request) -> ConsortiumService:
    settings: Settings = request.app.state.settings
    return ConsortiumService(
        repo=get_consortium_repo(request),
        clock=get_clock(request),
        cursor_signing_key=settings.cursor_signing_key_bytes,
    )


def _actor(request: Request, principal: Principal) -> ConsortiumActor:
    actor_type, actor_id = actor_from_principal(principal)
    return ConsortiumActor(
        tenant_id=principal.tenant_id,
        actor_type=actor_type,
        actor_id=actor_id,
        user_id=principal.user_id,
        request_id=getattr(request.state, "request_id", None),
    )


def _ident_out(ident: ConsortiumIdentifierView) -> ConsortiumIdentifierOut:
    return ConsortiumIdentifierOut(
        net_id=ident.net_id.hex(),
        key_id=ident.key_id,
        id_type=ident.id_type,
        risk_level=ident.risk_level,
        score=ident.score,
        reporting_banks=ident.reporting_banks,
        first_reported_at=ident.first_reported_at,
        last_signal_at=ident.last_signal_at,
        cluster_id=ident.cluster_id,
    )


def _cluster_out(c: ConsortiumClusterSummary) -> ClusterSummaryOut:
    return ClusterSummaryOut(
        cluster_id=c.cluster_id,
        size=c.size,
        confirmed_count=c.confirmed_count,
        risk_level=c.risk_level,
        computed_at=c.computed_at,
    )


@router.post("/signals", response_model=ShareSignalOut, status_code=201)
async def share_signal(
    request: Request,
    payload: ShareSignalRequest,
    principal: Annotated[Principal, Depends(require(Permission.CONSORTIUM_SHARE))],
) -> Response:
    svc = _svc(request)
    actor = _actor(request, principal)

    async def _exec() -> dict[str, Any]:
        receipt = await svc.share_signal(
            actor=actor,
            payload=ShareSignalInput(
                key_id=payload.key_id,
                net_id=parse_net_id_hex(payload.net_id),
                id_type=payload.id_type,
                signal=payload.signal,
                score=payload.score,
                evidence_ref=payload.evidence_ref,
                links=tuple(
                    ShareLinkInput(
                        net_id_a=parse_net_id_hex(lk.net_id_a),
                        net_id_b=parse_net_id_hex(lk.net_id_b),
                        link_type=lk.link_type,
                        weight=lk.weight,
                    )
                    for lk in payload.links
                ),
            ),
        )
        return ShareSignalOut(
            signal_id=receipt.signal_id,
            identifier=_ident_out(receipt.identifier),
            created_at=receipt.created_at,
        ).model_dump(mode="json")

    return await run_idempotent(
        request=request,
        principal=principal,
        body_dict=payload.model_dump(mode="json"),
        status_code=201,
        handler=_exec,
    )


@router.post("/lookup", response_model=ConsortiumLookupOut)
async def lookup_batch(
    request: Request,
    payload: ConsortiumLookupRequest,
    principal: Annotated[Principal, Depends(require(Permission.CONSORTIUM_LOOKUP))],
) -> ConsortiumLookupOut:
    hits = await _svc(request).lookup_batch(
        tenant_id=principal.tenant_id,
        net_id_hexes=payload.net_ids,
    )
    return ConsortiumLookupOut(
        items=[
            ConsortiumLookupItemOut(
                net_id=h.net_id.hex(),
                risk_level=h.risk_level,
                score=h.score,
                reporting_banks=h.reporting_banks,
                cluster_id=h.cluster_id,
                mobile_risk_level=h.mobile_risk_level,
                revoked=h.revoked,
            )
            for h in hits
        ]
    )


@router.get("/clusters", response_model=ClustersListOut)
async def list_clusters(
    request: Request,
    _principal: Annotated[Principal, Depends(require(Permission.CONSORTIUM_OPERATE))],
    risk_level: Annotated[ClusterRiskLevel | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: Annotated[str | None, Query()] = None,
) -> ClustersListOut:
    page = await _svc(request).list_clusters(
        risk_level=risk_level,
        limit=limit,
        cursor=cursor,
    )
    return ClustersListOut(
        items=[_cluster_out(c) for c in page.items],
        next_cursor=page.next_cursor,
        has_more=page.has_more,
    )


@router.get("/clusters/{cluster_id}", response_model=ClusterDetailOut)
async def get_cluster(
    request: Request,
    cluster_id: UUID,
    _principal: Annotated[Principal, Depends(require(Permission.CONSORTIUM_OPERATE))],
) -> ClusterDetailOut:
    detail = await _svc(request).get_cluster(cluster_id=cluster_id)
    return ClusterDetailOut(
        cluster_id=detail.summary.cluster_id,
        size=detail.summary.size,
        confirmed_count=detail.summary.confirmed_count,
        risk_level=detail.summary.risk_level,
        computed_at=detail.summary.computed_at,
        members=[_ident_out(m) for m in detail.members],
    )
