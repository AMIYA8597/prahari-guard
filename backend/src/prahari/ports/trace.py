"""Ports and DTO records for Phase B10 complaints, golden-hour traces, recommendations, and graph."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from prahari.domain.enums import (
    ActorType,
    ComplaintStatus,
    PaymentRail,
    RecommendationStatus,
    TraceStatus,
    TraceStrategy,
)


@dataclass(frozen=True, slots=True)
class TraceActor:
    """Tenant + actor context for mutating complaint and recommendation commands."""

    tenant_id: UUID
    actor_type: ActorType
    actor_id: str
    user_id: UUID | None
    request_id: str | None = None


@dataclass(frozen=True, slots=True)
class ComplaintRecord:
    """Persisted `prahari.complaints` row."""

    id: UUID
    tenant_id: UUID
    complaint_ref: str
    customer_id: UUID
    reported_at: datetime
    total_amount_paise: int
    txn_rrns: tuple[str, ...]
    status: ComplaintStatus
    created_at: datetime


@dataclass(frozen=True, slots=True)
class TraceRecord:
    """Persisted `prahari.traces` row."""

    id: UUID
    complaint_id: UUID
    requested_by_tenant_id: UUID
    strategy: TraceStrategy
    params: dict[str, Any]
    status: TraceStatus
    started_at: datetime | None
    finished_at: datetime | None
    truncated: bool
    total_seed_paise: int | None
    total_recoverable_paise: int | None
    total_exited_paise: int | None
    total_untraceable_paise: int | None
    summary: dict[str, Any] | None


@dataclass(frozen=True, slots=True)
class TraceRecommendationRecord:
    """Persisted `prahari.trace_recommendations` row scoped to the holding bank's tenant."""

    id: UUID
    trace_id: UUID
    tenant_id: UUID
    account_id: UUID
    hop: int
    tainted_paise: int
    recoverable_paise: int
    first_arrival_at: datetime
    rank: int
    status: RecommendationStatus
    hold_id: UUID | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class GraphNode:
    """Account node for Cytoscape neighbourhood visualisation."""

    id: str
    account_id: UUID | None
    bank_code: str | None
    is_root: bool = False
    is_external: bool = False


@dataclass(frozen=True, slots=True)
class GraphEdge:
    """Transaction edge in account neighbourhood."""

    txn_id: UUID
    source: str
    target: str
    amount_paise: int
    rail: PaymentRail
    direction: str
    rrn: str | None
    occurred_at: datetime


@dataclass(frozen=True, slots=True)
class AccountNeighbourhood:
    """Bounded tenant-scoped neighbourhood graph for an account."""

    root_account_id: UUID
    hops: int
    nodes: tuple[GraphNode, ...]
    edges: tuple[GraphEdge, ...]
    truncated: bool


@dataclass(frozen=True, slots=True)
class CreateComplaintCmd:
    actor: TraceActor
    complaint_ref: str
    customer_ref: str
    reported_at: datetime
    total_amount_paise: int
    txn_rrns: tuple[str, ...]
    narrative: str | None
    strategy: TraceStrategy
    now: datetime


class TraceRepository(Protocol):
    """Repository port for complaints, network-scoped golden-hour traces, recommendations, and graph."""

    async def create_complaint(self, cmd: CreateComplaintCmd) -> tuple[ComplaintRecord, TraceRecord]:
        """Persist complaint + QUEUED trace + `complaint.received` outbox event."""
        ...

    async def execute_trace(self, *, trace_id: UUID, now: datetime) -> TraceRecord:
        """Run bounded golden-hour taint trace in network scope and store recommendations."""
        ...

    async def get_trace(self, *, tenant_id: UUID, trace_id: UUID) -> TraceRecord | None:
        """Fetch trace header if owned by `tenant_id` (404 cross-tenant)."""
        ...

    async def list_traces(
        self,
        *,
        tenant_id: UUID,
        status: TraceStatus | None,
        limit: int,
    ) -> list[TraceRecord]:
        """List recent traces requested by `tenant_id`."""
        ...

    async def list_recommendations(
        self,
        *,
        tenant_id: UUID,
        trace_id: UUID,
    ) -> list[TraceRecommendationRecord]:
        """List trace recommendations belonging strictly to the holding bank's `tenant_id`."""
        ...

    async def accept_recommendation(
        self,
        *,
        actor: TraceActor,
        rec_id: UUID,
        now: datetime,
    ) -> tuple[TraceRecommendationRecord, UUID]:
        """Accept a PENDING recommendation in `tenant_id`, creating a PROPOSED SOP hold."""
        ...

    async def reject_recommendation(
        self,
        *,
        actor: TraceActor,
        rec_id: UUID,
        reason: str,
        now: datetime,
    ) -> TraceRecommendationRecord:
        """Reject a PENDING recommendation in `tenant_id`."""
        ...

    async def get_account_neighbourhood(
        self,
        *,
        tenant_id: UUID,
        account_id: UUID,
        hops: int,
        since: datetime | None,
    ) -> AccountNeighbourhood | None:
        """Compute bounded transaction neighbourhood graph inside `tenant_id`."""
        ...
