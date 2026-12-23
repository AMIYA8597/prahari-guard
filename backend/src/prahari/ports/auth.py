"""Ports for authentication lookups, nonce replay protection, rate limiting, and idempotency."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID

from prahari.domain.enums import ApiClientStatus, Role, TenantKind


@dataclass(frozen=True)
class MembershipRecord:
    tenant_id: UUID
    tenant_code: str
    tenant_kind: TenantKind
    role: Role
    display_name: str


@dataclass(frozen=True)
class TenantSummaryRecord:
    id: UUID
    code: str
    name: str
    kind: TenantKind
    bank_code: str | None
    demo_mode: bool


@dataclass(frozen=True)
class ApiClientAuthRecord:
    id: UUID
    tenant_id: UUID
    tenant_code: str
    tenant_kind: TenantKind
    key_hash: bytes
    signing_secret_enc: bytes
    scopes: tuple[str, ...]
    allowed_ips: tuple[str, ...]
    status: ApiClientStatus


@dataclass(frozen=True)
class ApiClientSummary:
    id: UUID
    tenant_id: UUID
    name: str
    key_prefix: str
    scopes: tuple[str, ...]
    allowed_ips: tuple[str, ...]
    status: ApiClientStatus
    last_used_at: datetime | None
    created_by: UUID
    created_at: datetime
    revoked_at: datetime | None


@dataclass(frozen=True)
class CreateApiClientCmd:
    client_id: UUID
    tenant_id: UUID
    name: str
    key_prefix: str
    key_hash: bytes
    signing_secret_enc: bytes
    scopes: list[str]
    allowed_ips: list[str] | None
    created_by: UUID
    created_at: datetime


@dataclass(frozen=True)
class UpsertMembershipCmd:
    tenant_id: UUID
    user_id: UUID
    role: Role
    display_name: str
    active: bool
    created_at: datetime
    changed_by: str  # principal id of the admin making the change (audited)


@dataclass(frozen=True)
class IdempotencyKeyRef:
    """Identifies one held idempotency key: the owner must present the same request hash."""

    tenant_id: UUID
    principal_id: str
    key: str
    request_hash: bytes


@dataclass(frozen=True)
class IdempotencyAcquireCmd:
    tenant_id: UUID
    principal_id: str
    key: str
    method: str
    path: str
    request_hash: bytes
    now: datetime
    expires_at: datetime
    # An IN_PROGRESS key created before this instant belongs to a request that crashed
    # or timed out; it may be taken over so legitimate retries are not blocked forever.
    in_progress_stale_before: datetime | None = None


@dataclass(frozen=True)
class IdempotencyLookupResult:
    outcome: Literal["ACQUIRED", "REPLAY", "CONFLICT", "IN_PROGRESS"]
    response_status: int | None = None
    response_body: dict[str, object] | None = None


@dataclass(frozen=True)
class RateLimitDecision:
    allowed: bool
    limit: int
    remaining: int
    reset_seconds: int
    retry_after_seconds: int
    source: Literal["redis", "memory_fallback"] = "memory_fallback"


class AuthRepository(Protocol):
    async def memberships_for_user(self, user_id: UUID) -> list[MembershipRecord]: ...

    async def api_client_by_prefix(self, prefix: str) -> ApiClientAuthRecord | None: ...

    async def list_api_clients(self, tenant_id: UUID) -> list[ApiClientSummary]: ...

    async def create_api_client(self, cmd: CreateApiClientCmd) -> ApiClientSummary: ...

    async def revoke_api_client(
        self,
        *,
        tenant_id: UUID,
        client_id: UUID,
        revoked_at: datetime,
        revoked_by: str,
    ) -> ApiClientSummary | None: ...

    async def list_memberships(self, tenant_id: UUID) -> list[tuple[UUID, Role, str, bool]]: ...

    async def upsert_membership(self, cmd: UpsertMembershipCmd) -> None: ...

    async def list_tenants(self, *, tenant_id: UUID | None = None) -> list[TenantSummaryRecord]: ...


class NonceStore(Protocol):
    async def check_and_record(
        self,
        api_client_id: UUID,
        nonce: str,
        seen_at: datetime,
        ttl_seconds: int,
    ) -> bool: ...


class RateLimiter(Protocol):
    async def check(
        self,
        *,
        principal_key: str,
        route_class: str,
        rate_per_sec: int,
        burst: int,
        now_seconds: float,
    ) -> RateLimitDecision: ...


class IdempotencyStore(Protocol):
    async def acquire(self, cmd: IdempotencyAcquireCmd) -> IdempotencyLookupResult: ...

    async def complete(
        self, ref: IdempotencyKeyRef, *, response_status: int, response_body: dict[str, object]
    ) -> None: ...

    async def release(self, ref: IdempotencyKeyRef, *, now: datetime) -> None:
        """Give up an IN_PROGRESS key after the handler failed so the client can retry."""
        ...


class TokenRevocationStore(Protocol):
    async def revoke_token(self, token_id: str, expires_at_ts: float) -> None: ...

    async def is_token_revoked(self, token_id: str, now_ts: float) -> bool: ...

    async def revoke_user_sessions(self, user_id: UUID, revoked_at_ts: float) -> None: ...

    async def user_revoked_before(self, user_id: UUID) -> float | None: ...
