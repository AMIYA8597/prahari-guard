"""Platform-scoped risk-feed admin routers."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from prahari.adapters.db.repositories.ingest_repo import PostgresRiskFeedRepository
from prahari.api.schemas.ingest import (
    MobileRiskBulkRequest,
    RevokedMobileBulkRequest,
    RiskFeedBulkResponse,
)
from prahari.api.security import get_db_engine, get_key_provider, require
from prahari.application.ingest.service import RiskFeedService
from prahari.domain.authz import Permission, Principal
from prahari.ports.ingest import RiskFeedRepository
from prahari.settings import Settings

router = APIRouter(prefix="/v1/admin/risk-feeds", tags=["risk-feeds"])


def get_risk_feed_service(request: Request) -> RiskFeedService:
    repo: RiskFeedRepository | None = getattr(request.app.state, "risk_feed_repo", None)
    if repo is None:
        repo = PostgresRiskFeedRepository(get_db_engine(request))
        request.app.state.risk_feed_repo = repo
    settings: Settings = request.app.state.settings
    return RiskFeedService(repo=repo, settings=settings, key_provider=get_key_provider(request))


@router.post("/mobile", response_model=RiskFeedBulkResponse)
async def ingest_mobile_risk(
    request: Request,
    payload: MobileRiskBulkRequest,
    _principal: Annotated[Principal, Depends(require(Permission.ADMIN_RISK_FEEDS))],
) -> RiskFeedBulkResponse:
    svc = get_risk_feed_service(request)
    return await svc.upsert_mobile_risk(payload)


@router.post("/revoked-mobiles", response_model=RiskFeedBulkResponse)
async def ingest_revoked_mobiles(
    request: Request,
    payload: RevokedMobileBulkRequest,
    _principal: Annotated[Principal, Depends(require(Permission.ADMIN_RISK_FEEDS))],
) -> RiskFeedBulkResponse:
    svc = get_risk_feed_service(request)
    return await svc.upsert_revoked_mobiles(payload)
