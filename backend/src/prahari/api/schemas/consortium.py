"""Pydantic v2 DTOs for Phase B11 consortium hub API."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from prahari.domain.consortium import MAX_LOOKUP_BATCH
from prahari.domain.enums import (
    ClusterRiskLevel,
    ConsortiumLinkType,
    ConsortiumRiskLevel,
    ConsortiumSignal,
    IdentifierType,
)


def _check_hex_digest(value: str) -> str:
    cleaned = value.strip().lower()
    if len(cleaned) != 64:  # noqa: PLR2004
        msg = "net_id must be a 64-character hex SHA-256 HMAC digest"
        raise ValueError(msg)
    bytes.fromhex(cleaned)
    return cleaned


HexDigest = Annotated[str, Field(min_length=64, max_length=64)]


class ConsortiumLinkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    net_id_a: HexDigest
    net_id_b: HexDigest
    link_type: ConsortiumLinkType
    weight: Decimal = Field(
        default=Decimal("1.0"), ge=Decimal("0"), le=Decimal("1000"), max_digits=10, decimal_places=4
    )

    @field_validator("net_id_a", "net_id_b")
    @classmethod
    def _val_hex(cls, v: str) -> str:
        return _check_hex_digest(v)


class ShareSignalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key_id: str = Field(min_length=1, max_length=32)
    net_id: HexDigest
    id_type: IdentifierType
    signal: ConsortiumSignal
    score: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("1"))
    evidence_ref: str | None = Field(default=None, max_length=256)
    links: list[ConsortiumLinkIn] = Field(default_factory=list, max_length=50)

    @field_validator("net_id")
    @classmethod
    def _val_net_id(cls, v: str) -> str:
        return _check_hex_digest(v)


class ConsortiumIdentifierOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    net_id: str
    key_id: str
    id_type: IdentifierType
    risk_level: ConsortiumRiskLevel
    score: Decimal
    reporting_banks: int
    first_reported_at: datetime
    last_signal_at: datetime
    cluster_id: UUID | None = None


class ShareSignalOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    signal_id: UUID
    identifier: ConsortiumIdentifierOut
    created_at: datetime


class ConsortiumLookupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    net_ids: list[HexDigest] = Field(min_length=1, max_length=MAX_LOOKUP_BATCH)

    @field_validator("net_ids")
    @classmethod
    def _val_net_ids(cls, values: list[str]) -> list[str]:
        return [_check_hex_digest(v) for v in values]


class ConsortiumLookupItemOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    net_id: str
    risk_level: ConsortiumRiskLevel | None = None
    score: Decimal | None = None
    reporting_banks: int | None = None
    cluster_id: UUID | None = None
    mobile_risk_level: str | None = None
    revoked: bool


class ConsortiumLookupOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ConsortiumLookupItemOut]


class ClusterSummaryOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cluster_id: UUID
    size: int
    confirmed_count: int
    risk_level: ClusterRiskLevel
    computed_at: datetime


class ClustersListOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ClusterSummaryOut]
    next_cursor: str | None = None
    has_more: bool


class ClusterDetailOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cluster_id: UUID
    size: int
    confirmed_count: int
    risk_level: ClusterRiskLevel
    computed_at: datetime
    members: list[ConsortiumIdentifierOut]
