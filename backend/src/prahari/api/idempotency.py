"""Request idempotency helper implementing Section S9.17."""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Any

import structlog
from fastapi import Request
from fastapi.responses import JSONResponse

from prahari.adapters.db.repositories.idempotency_repo import PostgresIdempotencyStore
from prahari.api.security import get_clock, get_db_engine
from prahari.core.errors import (
    IdempotencyConflictError,
    IdempotencyInProgressError,
    ValidationError,
)
from prahari.core.metrics import IDEMPOTENCY_STORE_ERRORS_TOTAL
from prahari.domain.authz import Principal
from prahari.ports.auth import IdempotencyAcquireCmd, IdempotencyKeyRef, IdempotencyStore
from prahari.settings import Settings

_MIN_KEY_LEN = 8
_MAX_KEY_LEN = 128
_TTL_HOURS = 24
_DEFAULT_LEASE_SECONDS = 120
_COMPLETE_ATTEMPTS = 3
_COMPLETE_BACKOFF_SECONDS = 0.05

_LOG = structlog.get_logger(__name__)


def get_idempotency_store(request: Request) -> IdempotencyStore:
    store: IdempotencyStore | None = getattr(request.app.state, "idempotency_store", None)
    if store is None:
        store = PostgresIdempotencyStore(get_db_engine(request))
        request.app.state.idempotency_store = store
    return store


def _in_progress_lease_seconds(request: Request) -> int:
    settings: Settings | None = getattr(request.app.state, "settings", None)
    return settings.IDEMPOTENCY_IN_PROGRESS_LEASE_SECONDS if settings is not None else _DEFAULT_LEASE_SECONDS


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
            in_progress_stale_before=now - timedelta(seconds=_in_progress_lease_seconds(request)),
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

    ref = IdempotencyKeyRef(
        tenant_id=principal.tenant_id, principal_id=principal.principal_id, key=key, request_hash=req_hash
    )
    try:
        result_body = await handler()
    except Exception:
        # Explicit boundary: free the key so a retry can run, then re-raise the handler's error
        # unchanged. A failing release must not mask it; the lease expiry frees the key anyway.
        try:
            await store.release(ref, now=clock.now())
        except Exception as rel_exc:  # never mask the handler's own error
            IDEMPOTENCY_STORE_ERRORS_TOTAL.labels(operation="release").inc()
            _LOG.error("idempotency_release_failed", error_type=type(rel_exc).__name__)
        raise
    await _complete_with_retry(store, ref, status_code=status_code, body=result_body)
    return JSONResponse(status_code=status_code, content=result_body)


async def _complete_with_retry(
    store: IdempotencyStore, ref: IdempotencyKeyRef, *, status_code: int, body: dict[str, Any]
) -> None:
    """Record the response for a handler whose transaction has already committed.

    The operation succeeded, so a bookkeeping failure here must not turn into a 500 (the client
    would retry a committed operation). Retry briefly; if the store stays unavailable, count and
    log it and still return the real result. The key then stays IN_PROGRESS until its lease
    expires (`IDEMPOTENCY_IN_PROGRESS_LEASE_SECONDS`), during which retries get 409 in-progress.
    """
    for attempt in range(1, _COMPLETE_ATTEMPTS + 1):
        try:
            await store.complete(ref, response_status=status_code, response_body=body)
        except Exception as exc:  # committed result must still be returned
            if attempt == _COMPLETE_ATTEMPTS:
                IDEMPOTENCY_STORE_ERRORS_TOTAL.labels(operation="complete").inc()
                _LOG.error("idempotency_complete_failed", attempts=attempt, error_type=type(exc).__name__)
                return
            await asyncio.sleep(_COMPLETE_BACKOFF_SECONDS * attempt)
        else:
            return
