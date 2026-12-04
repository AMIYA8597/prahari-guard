"""Request idempotency helper implementing Section S9.17."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse

from prahari.adapters.db.repositories.idempotency_repo import PostgresIdempotencyStore
from prahari.api.security import get_clock, get_db_engine
from prahari.core.errors import (
    IdempotencyConflictError,
    IdempotencyInProgressError,
    ValidationError,
)
from prahari.domain.authz import Principal
from prahari.ports.auth import IdempotencyAcquireCmd, IdempotencyStore

_MIN_KEY_LEN = 8
_MAX_KEY_LEN = 128
_TTL_HOURS = 24


def get_idempotency_store(request: Request) -> IdempotencyStore:
    store: IdempotencyStore | None = getattr(request.app.state, "idempotency_store", None)
    if store is None:
        store = PostgresIdempotencyStore(get_db_engine(request))
        request.app.state.idempotency_store = store
    return store


def _canonical_request_hash(method: str, path: str, body: dict[str, Any]) -> bytes:
    canonical = json.dumps(
        {"method": method.upper(), "path": path, "body": body},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(canonical).digest()


async def run_idempotent(
    *,
    request: Request,
    principal: Principal,
    body_dict: dict[str, Any],
    status_code: int,
    handler: Callable[[], Awaitable[dict[str, Any]]],
) -> JSONResponse:
    """Execute handler idempotently under Idempotency-Key (Section S9.17)."""
    key = request.headers.get("Idempotency-Key", "").strip()
    if not _MIN_KEY_LEN <= len(key) <= _MAX_KEY_LEN:
        msg = "Idempotency-Key header is required and must be 8..128 characters"
        raise ValidationError(msg)

    clock = get_clock(request)
    now = clock.now()
    store = get_idempotency_store(request)
    req_hash = _canonical_request_hash(request.method, request.url.path, body_dict)

    lookup = await store.acquire(
        IdempotencyAcquireCmd(
            tenant_id=principal.tenant_id,
            principal_id=principal.principal_id,
            key=key,
            method=request.method,
            path=request.url.path,
            request_hash=req_hash,
            now=now,
            expires_at=now + timedelta(hours=_TTL_HOURS),
        )
    )
    if lookup.outcome == "CONFLICT":
        msg = "Idempotency-Key already used with a different request payload"
        raise IdempotencyConflictError(msg)
    if lookup.outcome == "IN_PROGRESS":
        msg = "A request with this Idempotency-Key is currently in progress"
        raise IdempotencyInProgressError(msg)
    if lookup.outcome == "REPLAY":
        return JSONResponse(
            status_code=lookup.response_status or status_code,
            content=lookup.response_body or {},
            headers={"Idempotent-Replayed": "true"},
        )

    result_body = await handler()
    await store.complete(
        tenant_id=principal.tenant_id,
        principal_id=principal.principal_id,
        key=key,
        response_status=status_code,
        response_body=result_body,
    )
    return JSONResponse(status_code=status_code, content=result_body)
