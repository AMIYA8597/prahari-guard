"""Pydantic v2 DTOs for Phase B10 complaints, golden-hour traces, recommendations, and graph API."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from prahari.api.schemas.bounded import TxnRef
from prahari.domain.enums import PaymentRail, RecommendationStatus, TraceStatus, TraceStrategy


class CreateComplaintRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    complaint_ref: str = Field(min_length=3, max_length=128)
    customer_ref: str = Field(min_length=1, max_length=128)
    reported_at: AwareDatetime
    txn_rrns: list[TxnRef] = Field(min_length=1, max_length=50)
    total_amount_paise: int = Field(ge=1, le=1_000_000_000_000)  # bigint-safe upper bound
    narrative: str | None = Field(default=None, max_length=8000)
    strategy: TraceStrategy = TraceStrategy.HAIRCUT


class CreateComplaintOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    complaint_id: UUID
    trace_id: UUID
    status: TraceStatus


class TraceOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    complaint_id: UUID
    strategy: TraceStrategy
    status: TraceStatus
    started_at: datetime | None = None
    finished_at: datetime | None = None
    truncated: bool
    total_seed_paise: int | None = None
    total_recoverable_paise: int | None = None
    total_exited_paise: int | None = None
    total_untraceable_paise: int | None = None
    summary: dict[str, Any] | None = None


class TraceListOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[TraceOut]


class TraceRecommendationOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    trace_id: UUID
    account_id: UUID
    hop: int
    tainted_paise: int
    recoverable_paise: int
    first_arrival_at: datetime
    rank: int
    status: RecommendationStatus
    hold_id: UUID | None = None
    created_at: datetime


class TraceRecommendationsListOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    trace_id: UUID
    items: list[TraceRecommendationOut]


class AcceptRecommendationOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recommendation_id: UUID
    status: RecommendationStatus
    hold_id: UUID


class RejectRecommendationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=3, max_length=512)


class GraphNodeOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    account_id: UUID | None = None
    bank_code: str | None = None
    is_root: bool = False
    is_external: bool = False


class GraphEdgeOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    txn_id: UUID
    source: str
    target: str
    amount_paise: int
    rail: PaymentRail
    direction: str
    rrn: str | None = None
    occurred_at: datetime


class AccountNeighbourhoodOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    root_account_id: UUID
    hops: int
    nodes: list[GraphNodeOut]
    edges: list[GraphEdgeOut]
    truncated: bool
