"""Postgres SQLAlchemy Core idempotency store implementing Section S9.17."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncEngine

from prahari.adapters.db import tables
from prahari.adapters.db.uow import tenant_tx
from prahari.core.crypto import constant_time_eq
from prahari.domain.enums import IdempotencyStatus
from prahari.ports.auth import IdempotencyAcquireCmd, IdempotencyLookupResult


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

    async def complete(
        self,
        *,
        tenant_id: UUID,
        principal_id: str,
        key: str,
        response_status: int,
        response_body: dict[str, Any],
    ) -> None:
        async with tenant_tx(self._engine, tenant_id) as conn:
            await conn.execute(
                update(tables.idempotency_keys)
                .where(
                    tables.idempotency_keys.c.tenant_id == tenant_id,
                    tables.idempotency_keys.c.principal_id == principal_id,
                    tables.idempotency_keys.c.key == key,
                )
                .values(
                    status=IdempotencyStatus.COMPLETED.value,
                    response_status=response_status,
                    response_body=response_body,
                )
            )
