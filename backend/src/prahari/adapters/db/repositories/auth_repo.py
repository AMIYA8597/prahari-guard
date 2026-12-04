"""Postgres SQLAlchemy Core implementations for AuthRepository and NonceStore."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import insert, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncEngine

from prahari.adapters.db import tables
from prahari.adapters.db.uow import system_tx, tenant_tx
from prahari.domain.enums import ApiClientStatus, Role, TenantKind
from prahari.ports.auth import (
    ApiClientAuthRecord,
    ApiClientSummary,
    CreateApiClientCmd,
    MembershipRecord,
    UpsertMembershipCmd,
)


class PostgresAuthRepository:
    """Postgres-backed AuthRepository enforcing RLS via tenant_tx and pre-tenant RPCs."""

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def memberships_for_user(self, user_id: UUID) -> list[MembershipRecord]:
        async with system_tx(self._engine) as conn:
            res = await conn.execute(
                text(
                    "select tenant_id, tenant_code, tenant_kind, role, display_name "
                    "from prahari.memberships_for_user(:uid)"
                ),
                {"uid": user_id},
            )
            return [
                MembershipRecord(
                    tenant_id=row.tenant_id,
                    tenant_code=row.tenant_code,
                    tenant_kind=TenantKind(row.tenant_kind),
                    role=Role(row.role),
                    display_name=row.display_name,
                )
                for row in res.all()
            ]

    async def api_client_by_prefix(self, prefix: str) -> ApiClientAuthRecord | None:
        async with system_tx(self._engine) as conn:
            res = await conn.execute(
                text(
                    "select id, tenant_id, tenant_code, tenant_kind, key_hash, "
                    "signing_secret_enc, scopes, allowed_ips, status "
                    "from prahari.api_client_by_prefix(:prefix)"
                ),
                {"prefix": prefix},
            )
            row = res.first()
            if row is None:
                return None
            return ApiClientAuthRecord(
                id=row.id,
                tenant_id=row.tenant_id,
                tenant_code=row.tenant_code,
                tenant_kind=TenantKind(row.tenant_kind),
                key_hash=bytes(row.key_hash),
                signing_secret_enc=bytes(row.signing_secret_enc),
                scopes=tuple(row.scopes),
                allowed_ips=tuple(str(ip) for ip in (row.allowed_ips or ())),
                status=ApiClientStatus(row.status),
            )

    async def list_api_clients(self, tenant_id: UUID) -> list[ApiClientSummary]:
        async with tenant_tx(self._engine, tenant_id) as conn:
            res = await conn.execute(
                select(
                    tables.api_clients.c.id,
                    tables.api_clients.c.tenant_id,
                    tables.api_clients.c.name,
                    tables.api_clients.c.key_prefix,
                    tables.api_clients.c.scopes,
                    tables.api_clients.c.allowed_ips,
                    tables.api_clients.c.status,
                    tables.api_clients.c.last_used_at,
                    tables.api_clients.c.created_by,
                    tables.api_clients.c.created_at,
                    tables.api_clients.c.revoked_at,
                )
                .where(tables.api_clients.c.tenant_id == tenant_id)
                .order_by(tables.api_clients.c.created_at.desc())
            )
            return [
                ApiClientSummary(
                    id=row.id,
                    tenant_id=row.tenant_id,
                    name=row.name,
                    key_prefix=row.key_prefix,
                    scopes=tuple(row.scopes),
                    allowed_ips=tuple(str(ip) for ip in (row.allowed_ips or ())),
                    status=ApiClientStatus(row.status),
                    last_used_at=row.last_used_at,
                    created_by=row.created_by,
                    created_at=row.created_at,
                    revoked_at=row.revoked_at,
                )
                for row in res.all()
            ]

    async def create_api_client(self, cmd: CreateApiClientCmd) -> ApiClientSummary:
        async with tenant_tx(self._engine, cmd.tenant_id) as conn:
            await conn.execute(
                insert(tables.api_clients).values(
                    id=cmd.client_id,
                    tenant_id=cmd.tenant_id,
                    name=cmd.name,
                    key_prefix=cmd.key_prefix,
                    key_hash=cmd.key_hash,
                    signing_secret_enc=cmd.signing_secret_enc,
                    scopes=cmd.scopes,
                    allowed_ips=cmd.allowed_ips,
                    status=ApiClientStatus.ACTIVE.value,
                    last_used_at=None,
                    created_by=cmd.created_by,
                    created_at=cmd.created_at,
                    revoked_at=None,
                )
            )
        return ApiClientSummary(
            id=cmd.client_id,
            tenant_id=cmd.tenant_id,
            name=cmd.name,
            key_prefix=cmd.key_prefix,
            scopes=tuple(cmd.scopes),
            allowed_ips=tuple(cmd.allowed_ips or ()),
            status=ApiClientStatus.ACTIVE,
            last_used_at=None,
            created_by=cmd.created_by,
            created_at=cmd.created_at,
            revoked_at=None,
        )

    async def revoke_api_client(
        self,
        *,
        tenant_id: UUID,
        client_id: UUID,
        revoked_at: datetime,
    ) -> ApiClientSummary | None:
        async with tenant_tx(self._engine, tenant_id) as conn:
            res = await conn.execute(
                update(tables.api_clients)
                .where(
                    tables.api_clients.c.tenant_id == tenant_id,
                    tables.api_clients.c.id == client_id,
                )
                .values(status=ApiClientStatus.REVOKED.value, revoked_at=revoked_at)
                .returning(
                    tables.api_clients.c.id,
                    tables.api_clients.c.tenant_id,
                    tables.api_clients.c.name,
                    tables.api_clients.c.key_prefix,
                    tables.api_clients.c.scopes,
                    tables.api_clients.c.allowed_ips,
                    tables.api_clients.c.status,
                    tables.api_clients.c.last_used_at,
                    tables.api_clients.c.created_by,
                    tables.api_clients.c.created_at,
                    tables.api_clients.c.revoked_at,
                )
            )
            row = res.first()
            if row is None:
                return None
            return ApiClientSummary(
                id=row.id,
                tenant_id=row.tenant_id,
                name=row.name,
                key_prefix=row.key_prefix,
                scopes=tuple(row.scopes),
                allowed_ips=tuple(str(ip) for ip in (row.allowed_ips or ())),
                status=ApiClientStatus(row.status),
                last_used_at=row.last_used_at,
                created_by=row.created_by,
                created_at=row.created_at,
                revoked_at=row.revoked_at,
            )

    async def list_memberships(self, tenant_id: UUID) -> list[tuple[UUID, Role, str, bool]]:
        async with tenant_tx(self._engine, tenant_id) as conn:
            res = await conn.execute(
                select(
                    tables.memberships.c.user_id,
                    tables.memberships.c.role,
                    tables.memberships.c.display_name,
                    tables.memberships.c.active,
                )
                .where(tables.memberships.c.tenant_id == tenant_id)
                .order_by(tables.memberships.c.created_at.desc())
            )
            return [(row.user_id, Role(row.role), row.display_name, bool(row.active)) for row in res.all()]

    async def upsert_membership(self, cmd: UpsertMembershipCmd) -> None:
        async with tenant_tx(self._engine, cmd.tenant_id) as conn:
            stmt = (
                pg_insert(tables.memberships)
                .values(
                    tenant_id=cmd.tenant_id,
                    user_id=cmd.user_id,
                    role=cmd.role.value,
                    display_name=cmd.display_name,
                    active=cmd.active,
                    created_at=cmd.created_at,
                )
                .on_conflict_do_update(
                    index_elements=[
                        tables.memberships.c.tenant_id,
                        tables.memberships.c.user_id,
                        tables.memberships.c.role,
                    ],
                    set_={"display_name": cmd.display_name, "active": cmd.active},
                )
            )
            await conn.execute(stmt)


class PostgresNonceStore:
    """Replay-protection nonce store backed by prahari.request_nonces."""

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def check_and_record(
        self,
        api_client_id: UUID,
        nonce: str,
        seen_at: datetime,
        ttl_seconds: int,  # noqa: ARG002
    ) -> bool:
        async with system_tx(self._engine) as conn:
            stmt = (
                pg_insert(tables.request_nonces)
                .values(api_client_id=api_client_id, nonce=nonce, seen_at=seen_at)
                .on_conflict_do_nothing(
                    index_elements=[tables.request_nonces.c.api_client_id, tables.request_nonces.c.nonce]
                )
                .returning(tables.request_nonces.c.nonce)
            )
            res = await conn.execute(stmt)
            return res.first() is not None
