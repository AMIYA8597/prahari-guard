"""In-memory fakes and RSA/JWT helpers for B3 unit and API auth tests."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm

from prahari.core.crypto import constant_time_eq
from prahari.domain.enums import ApiClientStatus, Role, TenantKind
from prahari.ports.auth import (
    ApiClientAuthRecord,
    ApiClientSummary,
    CreateApiClientCmd,
    IdempotencyAcquireCmd,
    IdempotencyKeyRef,
    IdempotencyLookupResult,
    MembershipRecord,
    TenantSummaryRecord,
    UpsertMembershipCmd,
)


@dataclass
class RsaTestKeypair:
    kid: str
    private_key: rsa.RSAPrivateKey
    jwk_public: dict[str, Any]

    @classmethod
    def generate(cls, kid: str = "test-kid-1") -> RsaTestKeypair:
        priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        jwk_raw = json.loads(RSAAlgorithm.to_jwk(priv.public_key()))
        jwk_raw["kid"] = kid
        jwk_raw["use"] = "sig"
        jwk_raw["alg"] = "RS256"
        return cls(kid=kid, private_key=priv, jwk_public=jwk_raw)

    def mint_jwt(
        self,
        *,
        sub: str,
        iss: str,
        now: datetime,
        extra_claims: dict[str, Any] | None = None,
    ) -> str:
        payload: dict[str, Any] = {
            "sub": sub,
            "iss": iss,
            "aud": "authenticated",
            "iat": int(now.timestamp()),
            "nbf": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=10)).timestamp()),
        }
        if extra_claims:
            payload.update(extra_claims)
        return jwt.encode(payload, self.private_key, algorithm="RS256", headers={"kid": self.kid})


class FakeAuthRepository:
    """In-memory AuthRepository matching PostgresAuthRepository semantics."""

    def __init__(self) -> None:
        self.tenant_meta: dict[UUID, tuple[str, TenantKind]] = {}
        self.memberships: dict[tuple[UUID, UUID, Role], tuple[str, bool]] = {}
        self.clients: dict[UUID, tuple[ApiClientAuthRecord, ApiClientSummary]] = {}

    def register_tenant(self, tenant_id: UUID, code: str, kind: TenantKind = TenantKind.BANK) -> None:
        self.tenant_meta[tenant_id] = (code, kind)

    async def memberships_for_user(self, user_id: UUID) -> list[MembershipRecord]:
        out: list[MembershipRecord] = []
        for (tid, uid, role), (display_name, active) in self.memberships.items():
            if uid == user_id and active:
                code, kind = self.tenant_meta[tid]
                out.append(
                    MembershipRecord(
                        tenant_id=tid,
                        tenant_code=code,
                        tenant_kind=kind,
                        role=role,
                        display_name=display_name,
                    )
                )
        return out

    async def api_client_by_prefix(self, prefix: str) -> ApiClientAuthRecord | None:
        for auth_rec, summary in self.clients.values():
            if summary.key_prefix == prefix:
                return auth_rec
        return None

    async def list_api_clients(self, tenant_id: UUID) -> list[ApiClientSummary]:
        return [s for _, s in self.clients.values() if s.tenant_id == tenant_id]

    async def create_api_client(self, cmd: CreateApiClientCmd) -> ApiClientSummary:
        code, kind = self.tenant_meta[cmd.tenant_id]
        auth_rec = ApiClientAuthRecord(
            id=cmd.client_id,
            tenant_id=cmd.tenant_id,
            tenant_code=code,
            tenant_kind=kind,
            key_hash=cmd.key_hash,
            signing_secret_enc=cmd.signing_secret_enc,
            scopes=tuple(cmd.scopes),
            allowed_ips=tuple(cmd.allowed_ips or ()),
            status=ApiClientStatus.ACTIVE,
        )
        summary = ApiClientSummary(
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
        self.clients[cmd.client_id] = (auth_rec, summary)
        return summary

    async def revoke_api_client(
        self,
        *,
        tenant_id: UUID,
        client_id: UUID,
        revoked_at: datetime,
        revoked_by: str,
    ) -> ApiClientSummary | None:
        self.revoked_by = revoked_by  # last revoking principal, for assertions
        pair = self.clients.get(client_id)
        if pair is None:
            return None
        auth_rec, summary = pair
        if summary.tenant_id != tenant_id:
            return None
        new_auth = ApiClientAuthRecord(
            id=auth_rec.id,
            tenant_id=auth_rec.tenant_id,
            tenant_code=auth_rec.tenant_code,
            tenant_kind=auth_rec.tenant_kind,
            key_hash=auth_rec.key_hash,
            signing_secret_enc=auth_rec.signing_secret_enc,
            scopes=auth_rec.scopes,
            allowed_ips=auth_rec.allowed_ips,
            status=ApiClientStatus.REVOKED,
        )
        new_sum = ApiClientSummary(
            id=summary.id,
            tenant_id=summary.tenant_id,
            name=summary.name,
            key_prefix=summary.key_prefix,
            scopes=summary.scopes,
            allowed_ips=summary.allowed_ips,
            status=ApiClientStatus.REVOKED,
            last_used_at=summary.last_used_at,
            created_by=summary.created_by,
            created_at=summary.created_at,
            revoked_at=revoked_at,
        )
        self.clients[client_id] = (new_auth, new_sum)
        return new_sum

    async def list_memberships(self, tenant_id: UUID) -> list[tuple[UUID, Role, str, bool]]:
        return [
            (uid, role, name, active)
            for (tid, uid, role), (name, active) in self.memberships.items()
            if tid == tenant_id
        ]

    async def upsert_membership(self, cmd: UpsertMembershipCmd) -> None:
        self.memberships[(cmd.tenant_id, cmd.user_id, cmd.role)] = (cmd.display_name, cmd.active)

    async def list_tenants(self, *, tenant_id: UUID | None = None) -> list[TenantSummaryRecord]:
        items: list[TenantSummaryRecord] = []
        for tid, (code, kind) in sorted(self.tenant_meta.items(), key=lambda kv: kv[1][0]):
            if tenant_id is not None and tid != tenant_id:
                continue
            bank_code = code if kind is TenantKind.BANK else None
            items.append(
                TenantSummaryRecord(
                    id=tid,
                    code=code,
                    name=f"{code} (Synthetic)",
                    kind=kind,
                    bank_code=bank_code,
                    demo_mode=True,
                )
            )
        return items


class FakeNonceStore:
    def __init__(self) -> None:
        self.seen: set[tuple[UUID, str]] = set()

    async def check_and_record(
        self,
        api_client_id: UUID,
        nonce: str,
        seen_at: datetime,  # noqa: ARG002
        ttl_seconds: int,  # noqa: ARG002
    ) -> bool:
        pair = (api_client_id, nonce)
        if pair in self.seen:
            return False
        self.seen.add(pair)
        return True


class FakeIdempotencyStore:
    def __init__(self) -> None:
        self.records: dict[tuple[UUID, str, str], dict[str, Any]] = {}

    async def acquire(self, cmd: IdempotencyAcquireCmd) -> IdempotencyLookupResult:
        rec_key = (cmd.tenant_id, cmd.principal_id, cmd.key)
        existing = self.records.get(rec_key)
        if existing is not None and (
            existing["expires_at"] <= cmd.now
            or (
                existing["status"] == "IN_PROGRESS"
                and cmd.in_progress_stale_before is not None
                and existing["created_at"] < cmd.in_progress_stale_before
                and existing["request_hash"] == cmd.request_hash
            )
        ):
            existing = None
        if existing is None:
            self.records[rec_key] = {
                "method": cmd.method,
                "path": cmd.path,
                "request_hash": cmd.request_hash,
                "status": "IN_PROGRESS",
                "response_status": None,
                "response_body": None,
                "created_at": cmd.now,
                "expires_at": cmd.expires_at,
            }
            return IdempotencyLookupResult(outcome="ACQUIRED")
        if not constant_time_eq(existing["request_hash"], cmd.request_hash):
            return IdempotencyLookupResult(outcome="CONFLICT")
        if existing["status"] == "IN_PROGRESS":
            return IdempotencyLookupResult(outcome="IN_PROGRESS")
        return IdempotencyLookupResult(
            outcome="REPLAY",
            response_status=existing["response_status"],
            response_body=dict(existing["response_body"] or {}),
        )

    async def complete(
        self, ref: IdempotencyKeyRef, *, response_status: int, response_body: dict[str, Any]
    ) -> None:
        rec = self.records[(ref.tenant_id, ref.principal_id, ref.key)]
        if rec["status"] != "IN_PROGRESS" or rec["request_hash"] != ref.request_hash:
            return
        rec["status"] = "COMPLETED"
        rec["response_status"] = response_status
        rec["response_body"] = response_body

    async def release(self, ref: IdempotencyKeyRef, *, now: datetime) -> None:
        rec = self.records.get((ref.tenant_id, ref.principal_id, ref.key))
        if rec is not None and rec["status"] == "IN_PROGRESS" and rec["request_hash"] == ref.request_hash:
            rec["expires_at"] = now
