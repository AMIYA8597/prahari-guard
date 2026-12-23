"""Bank data ingestion routers."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from prahari.adapters.db.repositories.ingest_repo import PostgresIngestRepository
from prahari.api.schemas.bounded import AccountRef, CustomerRef
from prahari.api.schemas.ingest import (
    AddVpaRequest,
    AddVpaResponse,
    BatchTransactionRequest,
    BatchTransactionResponse,
    IngestTransactionRequest,
    IngestTransactionResponse,
    LiquidityEventRequest,
    LiquidityEventResponse,
    UpsertAccountRequest,
    UpsertAccountResponse,
    UpsertCustomerRequest,
    UpsertCustomerResponse,
)
from prahari.api.security import get_clock, get_db_engine, get_key_provider, require
from prahari.application.ingest.service import IngestService
from prahari.domain.authz import Permission, Principal
from prahari.ports.ingest import IngestRepository
from prahari.settings import Settings

router = APIRouter(prefix="/v1", tags=["ingest"])


def get_ingest_service(request: Request) -> IngestService:
    repo: IngestRepository | None = getattr(request.app.state, "ingest_repo", None)
    if repo is None:
        repo = PostgresIngestRepository(get_db_engine(request))
        request.app.state.ingest_repo = repo
    settings: Settings = request.app.state.settings
    return IngestService(
        repo=repo,
        settings=settings,
        clock=get_clock(request),
        key_provider=get_key_provider(request),
    )


@router.put("/customers/{external_ref}", response_model=UpsertCustomerResponse)
async def upsert_customer(
    request: Request,
    external_ref: CustomerRef,
    payload: UpsertCustomerRequest,
    principal: Annotated[Principal, Depends(require(Permission.INGEST_WRITE))],
) -> UpsertCustomerResponse:
    svc = get_ingest_service(request)
    return await svc.upsert_customer(principal.tenant_id, external_ref, payload)


@router.put("/accounts/{account_ref}", response_model=UpsertAccountResponse)
async def upsert_account(
    request: Request,
    account_ref: AccountRef,
    payload: UpsertAccountRequest,
    principal: Annotated[Principal, Depends(require(Permission.INGEST_WRITE))],
) -> UpsertAccountResponse:
    svc = get_ingest_service(request)
    return await svc.upsert_account(principal.tenant_id, account_ref, payload)


@router.post("/accounts/{account_ref}/vpas", response_model=AddVpaResponse, status_code=201)
async def add_vpa(
    request: Request,
    account_ref: AccountRef,
    payload: AddVpaRequest,
    principal: Annotated[Principal, Depends(require(Permission.INGEST_WRITE))],
) -> AddVpaResponse:
    svc = get_ingest_service(request)
    return await svc.add_vpa(principal.tenant_id, account_ref, payload)


@router.post("/liquidity-events", response_model=LiquidityEventResponse, status_code=201)
async def record_liquidity_event(
    request: Request,
    payload: LiquidityEventRequest,
    principal: Annotated[Principal, Depends(require(Permission.INGEST_WRITE))],
) -> LiquidityEventResponse:
    svc = get_ingest_service(request)
    return await svc.record_liquidity_event(principal.tenant_id, payload)


@router.post("/transactions", response_model=IngestTransactionResponse, status_code=201)
async def ingest_transaction(
    request: Request,
    payload: IngestTransactionRequest,
    principal: Annotated[Principal, Depends(require(Permission.INGEST_WRITE))],
) -> IngestTransactionResponse:
    svc = get_ingest_service(request)
    return await svc.ingest_transaction(principal.tenant_id, payload)


@router.post("/transactions:batch", response_model=BatchTransactionResponse)
async def ingest_transactions_batch(
    request: Request,
    payload: BatchTransactionRequest,
    principal: Annotated[Principal, Depends(require(Permission.INGEST_WRITE))],
) -> BatchTransactionResponse:
    svc = get_ingest_service(request)
    return await svc.ingest_batch(principal.tenant_id, payload)
