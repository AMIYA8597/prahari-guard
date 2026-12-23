"""Postgres SQLAlchemy Core idempotency store implementing Section S9.17."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import and_, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncEngine

from prahari.adapters.db import tables
from prahari.adapters.db.uow import tenant_tx
from prahari.core.crypto import constant_time_eq
from prahari.domain.enums import IdempotencyStatus
from prahari.ports.auth import IdempotencyAcquireCmd, IdempotencyKeyRef, IdempotencyLookupResult


class PostgresIdempotencyStore:
    """Tenant-scoped idempotency key store backed by prahari.idempotency_keys."""

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def acquire(self, cmd: IdempotencyAcquireCmd) -> IdempotencyLookupResult:
        async with tenant_tx(self._engine, cmd.tenant_id) as conn:
            stmt = (
                pg_insert(tables.idempotency_keys)
                .values(
                    tenant_id=cmd.tenant_id,
                    principal_id=cmd.principal_id,
                    key=cmd.key,
                    method=cmd.method,
                    path=cmd.path,
                    request_hash=cmd.request_hash,
                    status=IdempotencyStatus.IN_PROGRESS.value,
                    response_status=None,
                    response_body=None,
                    created_at=cmd.now,
                    expires_at=cmd.expires_at,
                )
                .on_conflict_do_nothing(
                    index_elements=[
                        tables.idempotency_keys.c.tenant_id,
                        tables.idempotency_keys.c.principal_id,
                        tables.idempotency_keys.c.key,
                    ]
                )
                .returning(tables.idempotency_keys.c.key)
            )
            inserted = (await conn.execute(stmt)).first()
            if inserted is not None:
                return IdempotencyLookupResult(outcome="ACQUIRED")
            if await self._reclaim(conn, cmd):
                return IdempotencyLookupResult(outcome="ACQUIRED")

            existing = (
                await conn.execute(
                    select(
                        tables.idempotency_keys.c.request_hash,
                        tables.idempotency_keys.c.status,
                        tables.idempotency_keys.c.response_status,
                        tables.idempotency_keys.c.response_body,
                    ).where(
                        tables.idempotency_keys.c.tenant_id == cmd.tenant_id,
                        tables.idempotency_keys.c.principal_id == cmd.principal_id,
                        tables.idempotency_keys.c.key == cmd.key,
                    )
                )
            ).one()

            if not constant_time_eq(bytes(existing.request_hash), cmd.request_hash):
                return IdempotencyLookupResult(outcome="CONFLICT")
            if existing.status == IdempotencyStatus.IN_PROGRESS.value:
                return IdempotencyLookupResult(outcome="IN_PROGRESS")
            return IdempotencyLookupResult(
                outcome="REPLAY",
                response_status=existing.response_status,
                response_body=dict(existing.response_body or {}),
            )

    @staticmethod
    async def _reclaim(conn: Any, cmd: IdempotencyAcquireCmd) -> bool:
        """Take over an expired key, or an IN_PROGRESS key whose request was abandoned.

        The conditional UPDATE locks the row, so of two concurrent retries only one
        wins; the loser re-evaluates the predicate against the fresh row and misses.
        """
        keys = tables.idempotency_keys.c
        reclaimable = keys.expires_at <= cmd.now
        if cmd.in_progress_stale_before is not None:
            reclaimable = or_(
                reclaimable,
                and_(
                    keys.status == IdempotencyStatus.IN_PROGRESS.value,
                    keys.created_at < cmd.in_progress_stale_before,
                    # Only the same request may take over an abandoned key; a different
                    # body under the same key stays a CONFLICT even after the lease.
                    keys.request_hash == cmd.request_hash,
                ),
            )
        row = (
            await conn.execute(
                update(tables.idempotency_keys)
                .where(
                    keys.tenant_id == cmd.tenant_id,
                    keys.principal_id == cmd.principal_id,
                    keys.key == cmd.key,
                    reclaimable,
                )
                .values(
                    method=cmd.method,
                    path=cmd.path,
                    request_hash=cmd.request_hash,
                    status=IdempotencyStatus.IN_PROGRESS.value,
                    response_status=None,
                    response_body=None,
                    created_at=cmd.now,
                    expires_at=cmd.expires_at,
                )
                .returning(keys.key)
            )
        ).first()
        return row is not None

    async def release(self, ref: IdempotencyKeyRef, *, now: datetime) -> None:
        """Expire an IN_PROGRESS key after a failed handler (the API role has no DELETE grant).

        Scoped to the caller's request hash so a stale handler cannot free a key that a
        later retry has since reclaimed.
        """
        keys = tables.idempotency_keys.c
        async with tenant_tx(self._engine, ref.tenant_id) as conn:
            await conn.execute(
                update(tables.idempotency_keys)
                .where(
                    keys.tenant_id == ref.tenant_id,
                    keys.principal_id == ref.principal_id,
                    keys.key == ref.key,
                    keys.status == IdempotencyStatus.IN_PROGRESS.value,
                    keys.request_hash == ref.request_hash,
                )
                .values(expires_at=now)
            )

    async def complete(
        self, ref: IdempotencyKeyRef, *, response_status: int, response_body: dict[str, Any]
    ) -> None:
        keys = tables.idempotency_keys.c
        async with tenant_tx(self._engine, ref.tenant_id) as conn:
            await conn.execute(
                update(tables.idempotency_keys)
                .where(
                    keys.tenant_id == ref.tenant_id,
                    keys.principal_id == ref.principal_id,
                    keys.key == ref.key,
                    # Only the request that holds the key may record its response.
                    keys.status == IdempotencyStatus.IN_PROGRESS.value,
                    keys.request_hash == ref.request_hash,
                )
                .values(
                    status=IdempotencyStatus.COMPLETED.value,
                    response_status=response_status,
                    response_body=response_body,
                )
            )
