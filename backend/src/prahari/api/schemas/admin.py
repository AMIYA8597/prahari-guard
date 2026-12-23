"""Pydantic schemas for identity, API clients, and memberships endpoints."""

from __future__ import annotations

import ipaddress
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from prahari.domain.authz import validate_machine_scopes
from prahari.domain.enums import ApiClientStatus, Role, TenantKind


class MeResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    principal_id: str
    kind: str
    tenant_id: UUID
    tenant_code: str
    tenant_kind: TenantKind
    roles: list[Role]
    permissions: list[str]
    display_name: str
    aal: str | None = None


class CreateApiClientRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=80)
    scopes: list[str] = Field(min_length=1, max_length=40)
    allowed_ips: list[str] | None = Field(default=None, max_length=20)
    environment: str = Field(default="test", pattern=r"^(live|test)$")

    @field_validator("allowed_ips")
    @classmethod
    def _valid_cidrs(cls, v: list[str] | None) -> list[str] | None:
        # Reject bad CIDRs with a 422 here instead of a database error (500) later.
        if v is None:
            return None
        out: list[str] = []
        for raw in v:
            try:
                out.append(str(ipaddress.ip_network(raw.strip(), strict=False)))
            except ValueError as exc:
                msg = f"Invalid IP or CIDR in allowed_ips: {raw[:64]!r}"
                raise ValueError(msg) from exc
        return out

    @field_validator("scopes")
    @classmethod
    def _check_scopes(cls, val: list[str]) -> list[str]:
        return validate_machine_scopes(val)


class ApiClientResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    tenant_id: UUID
    name: str
    key_prefix: str
    scopes: list[str]
    allowed_ips: list[str]
    status: ApiClientStatus
    last_used_at: datetime | None
    created_by: UUID
    created_at: datetime
    revoked_at: datetime | None


class CreateApiClientResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client: ApiClientResponse
    api_key: str
    signing_secret_b64: str


class UpsertMembershipRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: UUID
    role: Role
    display_name: str = Field(min_length=1, max_length=80)
    active: bool = True


class MembershipResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: UUID
    role: Role
    display_name: str
    active: bool


class TenantMembershipOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tenant_id: UUID
    tenant_code: str
    tenant_kind: TenantKind
    roles: list[Role]
    display_name: str


class TenantSummaryOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    code: str
    name: str
    kind: TenantKind
    bank_code: str | None = None
    demo_mode: bool
