"""Postgres implementation of the dashboard summary port (RLS-scoped counts)."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import ColumnElement, Table, func, select
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from prahari.adapters.db import tables
from prahari.adapters.db.uow import tenant_tx
from prahari.domain.enums import AlertStatus, CaseStatus, HoldState, PaymentState, TraceStatus
from prahari.ports.dashboard import DashboardCounts, DashboardSection

OPEN_CASE_STATUSES = (
    CaseStatus.NEW,
    CaseStatus.IN_REVIEW,
    CaseStatus.ACTION_PENDING_APPROVAL,
    CaseStatus.ACTIONED,
)
PROPOSED_HOLD_STATES = (HoldState.PROPOSED, HoldState.PENDING_SECOND_APPROVAL)
APPROVED_HOLD_STATES = (
    HoldState.ACTIVE_AWAITING_EXPLANATION,
    HoldState.UNDER_REVIEW,
    HoldState.CONTINUED_REPORTED,
)
ACTIVE_TRACE_STATUSES = (TraceStatus.QUEUED, TraceStatus.RUNNING, TraceStatus.DONE)


async def _count(conn: AsyncConnection, table: Table, *conds: ColumnElement[bool]) -> int:
    return int((await conn.execute(select(func.count()).select_from(table).where(*conds))).scalar_one())


class PostgresDashboardRepository:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def summarize(self, *, tenant_id: UUID, sections: frozenset[DashboardSection]) -> DashboardCounts:
        t = tables
        counts: dict[str, int] = {}
        async with tenant_tx(self._engine, tenant_id) as conn:
            demo_mode = bool(
                (
                    await conn.execute(select(t.tenants.c.demo_mode).where(t.tenants.c.id == tenant_id))
                ).scalar_one_or_none()
            )
            if DashboardSection.ALERTS in sections:
                counts["open_alerts"] = await _count(
                    conn,
                    t.alerts,
                    t.alerts.c.tenant_id == tenant_id,
                    t.alerts.c.status == AlertStatus.OPEN.value,
                )
            if DashboardSection.CASES in sections:
                counts["open_cases"] = await _count(
                    conn,
                    t.cases,
                    t.cases.c.tenant_id == tenant_id,
                    t.cases.c.status.in_([s.value for s in OPEN_CASE_STATUSES]),
                )
                counts["quarantined_evidence"] = await _count(
                    conn,
                    t.evidence_files,
                    t.evidence_files.c.tenant_id == tenant_id,
                    t.evidence_files.c.quarantine_status == "QUARANTINED",
                )
            if DashboardSection.HOLDS in sections:
                counts["proposed_holds"] = await _count(
                    conn,
                    t.holds,
                    t.holds.c.tenant_id == tenant_id,
                    t.holds.c.state.in_([s.value for s in PROPOSED_HOLD_STATES]),
                )
                counts["approved_holds"] = await _count(
                    conn,
                    t.holds,
                    t.holds.c.tenant_id == tenant_id,
                    t.holds.c.state.in_([s.value for s in APPROVED_HOLD_STATES]),
                )
            if DashboardSection.PAYMENTS in sections:
                counts["review_decisions"] = await _count(
                    conn,
                    t.payment_decisions,
                    t.payment_decisions.c.tenant_id == tenant_id,
                    t.payment_decisions.c.state == PaymentState.UNDER_REVIEW.value,
                )
            if DashboardSection.TRACES in sections:
                counts["active_traces"] = await _count(
                    conn,
                    t.traces,
                    t.traces.c.requested_by_tenant_id == tenant_id,
                    t.traces.c.status.in_([s.value for s in ACTIVE_TRACE_STATUSES]),
                )
        return DashboardCounts(**counts, mode="demo" if demo_mode else "live")
