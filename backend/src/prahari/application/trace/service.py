"""Application orchestration for complaints, golden-hour money trail, and graph neighbourhood."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from prahari.core.clock import Clock
from prahari.core.errors import NotFoundError
from prahari.domain.enums import TraceStatus, TraceStrategy
from prahari.ports.trace import (
    AccountNeighbourhood,
    ComplaintRecord,
    CreateComplaintCmd,
    TraceActor,
    TraceRecommendationRecord,
    TraceRecord,
    TraceRepository,
)


@dataclass(frozen=True, slots=True)
class FileComplaintInput:
    """Command payload for filing a victim APP scam complaint."""

    complaint_ref: str
    customer_ref: str
    reported_at: datetime
    txn_rrns: tuple[str, ...]
    total_amount_paise: int
    narrative: str | None
    strategy: TraceStrategy = TraceStrategy.HAIRCUT


class TraceService:
    """Use-case service for complaints, cross-bank trace execution, recommendations, and graphs."""

    def __init__(self, *, repo: TraceRepository, clock: Clock) -> None:
        self.repo = repo
        self.clock = clock

    async def file_complaint(
        self,
        *,
        actor: TraceActor,
        payload: FileComplaintInput,
    ) -> tuple[ComplaintRecord, TraceRecord]:
        return await self.repo.create_complaint(
            CreateComplaintCmd(
                actor=actor,
                complaint_ref=payload.complaint_ref,
                customer_ref=payload.customer_ref,
                reported_at=payload.reported_at,
                total_amount_paise=payload.total_amount_paise,
                txn_rrns=payload.txn_rrns,
                narrative=payload.narrative,
                strategy=payload.strategy,
                now=self.clock.now(),
            )
        )

    async def run_trace_job(self, *, trace_id: UUID) -> TraceRecord:
        return await self.repo.execute_trace(trace_id=trace_id, now=self.clock.now())

    async def get_trace(self, *, tenant_id: UUID, trace_id: UUID) -> TraceRecord:
        tr = await self.repo.get_trace(tenant_id=tenant_id, trace_id=trace_id)
        if tr is None:
            msg = "Trace not found"
            raise NotFoundError(msg)
        return tr

    async def list_traces(
        self,
        *,
        tenant_id: UUID,
        status: TraceStatus | None = None,
        limit: int = 50,
    ) -> list[TraceRecord]:
        return await self.repo.list_traces(tenant_id=tenant_id, status=status, limit=limit)

    async def list_recommendations(
        self,
        *,
        tenant_id: UUID,
        trace_id: UUID,
    ) -> list[TraceRecommendationRecord]:
        return await self.repo.list_recommendations(tenant_id=tenant_id, trace_id=trace_id)

    async def accept_recommendation(
        self,
        *,
        actor: TraceActor,
        rec_id: UUID,
    ) -> tuple[TraceRecommendationRecord, UUID]:
        return await self.repo.accept_recommendation(
            actor=actor,
            rec_id=rec_id,
            now=self.clock.now(),
        )

    async def reject_recommendation(
        self,
        *,
        actor: TraceActor,
        rec_id: UUID,
        reason: str,
    ) -> TraceRecommendationRecord:
        return await self.repo.reject_recommendation(
            actor=actor,
            rec_id=rec_id,
            reason=reason,
            now=self.clock.now(),
        )

    async def get_neighbourhood(
        self,
        *,
        tenant_id: UUID,
        account_id: UUID,
        hops: int = 2,
        since: datetime | None = None,
    ) -> AccountNeighbourhood:
        g = await self.repo.get_account_neighbourhood(
            tenant_id=tenant_id,
            account_id=account_id,
            hops=hops,
            since=since,
        )
        if g is None:
            msg = "Account not found"
            raise NotFoundError(msg)
        return g
