"""Ports and DTO records for Phase B11 consortium hub sharing, lookup, and clustering."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Protocol
from uuid import UUID

from prahari.domain.enums import (
    ActorType,
    ClusterRiskLevel,
    ConsortiumLinkType,
    ConsortiumRiskLevel,
    ConsortiumSignal,
    IdentifierType,
)


@dataclass(frozen=True, slots=True)
class ConsortiumActor:
    """Authenticated caller context for consortium signal submission or hub reads."""

    tenant_id: UUID
    actor_type: ActorType
    actor_id: str
    user_id: UUID | None
    request_id: str | None = None


@dataclass(frozen=True, slots=True)
class LinkInput:
    """Optional identifier linkage submitted with a consortium signal."""

    net_id_a: bytes
    net_id_b: bytes
    link_type: ConsortiumLinkType
    weight: Decimal = Decimal("1.0")


@dataclass(frozen=True, slots=True)
class ShareSignalCmd:
    """Command payload to record a bank's risk signal against a hashed `net_id`."""

    actor: ConsortiumActor
    key_id: str
    net_id: bytes
    id_type: IdentifierType
    signal: ConsortiumSignal
    score: Decimal | None
    evidence_ref: str | None
    links: tuple[LinkInput, ...]
    now: datetime


@dataclass(frozen=True, slots=True)
class ConsortiumIdentifierView:
    """Consortium hub aggregate row for one hashed identifier (`net_id`)."""

    net_id: bytes
    key_id: str
    id_type: IdentifierType
    risk_level: ConsortiumRiskLevel
    score: Decimal
    reporting_banks: int
    first_reported_at: datetime
    last_signal_at: datetime
    cluster_id: UUID | None


@dataclass(frozen=True, slots=True)
class ConsortiumSignalReceipt:
    """Result of sharing a risk signal into the consortium hub."""

    signal_id: UUID
    identifier: ConsortiumIdentifierView
    created_at: datetime


@dataclass(frozen=True, slots=True)
class ConsortiumLookupHit:
    """Single identifier result returned by `prahari.consortium_lookup`."""

    net_id: bytes
    risk_level: ConsortiumRiskLevel | None
    score: Decimal | None
    reporting_banks: int | None
    cluster_id: UUID | None
    mobile_risk_level: str | None
    revoked: bool


@dataclass(frozen=True, slots=True)
class ConsortiumClusterSummary:
    """Persisted `prahari.consortium_clusters` summary."""

    cluster_id: UUID
    size: int
    confirmed_count: int
    risk_level: ClusterRiskLevel
    computed_at: datetime


@dataclass(frozen=True, slots=True)
class ConsortiumClusterDetail:
    """Consortium cluster summary with its hashed member identifiers."""

    summary: ConsortiumClusterSummary
    members: tuple[ConsortiumIdentifierView, ...]


class ConsortiumRepository(Protocol):
    """Repository port for consortium hub sharing, batch lookup, and DSU clustering."""

    async def share_signal(self, cmd: ShareSignalCmd) -> ConsortiumSignalReceipt:
        """Persist `consortium_signals` row, recompute identifier aggregate, and emit outbox event."""
        ...

    async def lookup_batch(
        self,
        *,
        tenant_id: UUID,
        net_ids: list[bytes],
    ) -> list[ConsortiumLookupHit]:
        """Lookup up to 500 hashed `net_id` values via security-definer lookup."""
        ...

    async def recompute_clusters(self, *, now: datetime) -> list[ConsortiumClusterSummary]:
        """Run S9.12 union-find cluster computation across `consortium_links` in hub scope."""
        ...

    async def list_clusters(
        self,
        *,
        risk_level: ClusterRiskLevel | None,
        limit: int,
        after: tuple[datetime, UUID] | None,
    ) -> list[ConsortiumClusterSummary]:
        """List computed consortium clusters in hub scope (cursor-paginated)."""
        ...

    async def get_cluster(self, *, cluster_id: UUID) -> ConsortiumClusterDetail | None:
        """Fetch one cluster summary and its hashed member identifiers, or None if missing."""
        ...
