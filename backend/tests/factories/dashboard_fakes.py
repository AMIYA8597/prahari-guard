"""In-memory DashboardRepository over the in-memory fakes' public stores (test-only)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from prahari.adapters.db.repositories.dashboard_repo import (
    ACTIVE_TRACE_STATUSES,
    APPROVED_HOLD_STATES,
    OPEN_CASE_STATUSES,
    PROPOSED_HOLD_STATES,
)
from prahari.domain.enums import AlertStatus, PaymentState
from prahari.ports.dashboard import DashboardCounts, DashboardSection


class InMemoryDashboardRepository:
    """Same counting rules as the Postgres adapter, applied to the fakes' dict stores."""

    def __init__(
        self,
        *,
        cases_repo: Any = None,
        holds_repo: Any = None,
        payments_repo: Any = None,
        trace_repo: Any = None,
    ) -> None:
        self._cases = cases_repo
        self._holds = holds_repo
        self._payments = payments_repo
        self._traces = trace_repo

    async def summarize(self, *, tenant_id: UUID, sections: frozenset[DashboardSection]) -> DashboardCounts:
        def mine(store: dict[tuple[UUID, UUID], Any]) -> list[Any]:
            return [v for (t, _), v in store.items() if t == tenant_id]

        counts: dict[str, int] = {}
        if DashboardSection.ALERTS in sections and self._cases is not None:
            counts["open_alerts"] = sum(a.status is AlertStatus.OPEN for a in mine(self._cases.alerts))
        if DashboardSection.CASES in sections and self._cases is not None:
            counts["open_cases"] = sum(c.status in OPEN_CASE_STATUSES for c in mine(self._cases.cases))
        if DashboardSection.HOLDS in sections and self._holds is not None:
            holds = mine(self._holds.holds)
            counts["proposed_holds"] = sum(h.state in PROPOSED_HOLD_STATES for h in holds)
            counts["approved_holds"] = sum(h.state in APPROVED_HOLD_STATES for h in holds)
        if DashboardSection.PAYMENTS in sections and self._payments is not None:
            counts["review_decisions"] = sum(
                d.state is PaymentState.UNDER_REVIEW for d in mine(self._payments.decisions)
            )
        if DashboardSection.TRACES in sections and self._traces is not None:
            counts["active_traces"] = sum(
                tr.requested_by_tenant_id == tenant_id and tr.status in ACTIVE_TRACE_STATUSES
                for tr in self._traces.traces.values()
            )
        return DashboardCounts(**counts, mode="in_memory")
