"""Port for the analyst dashboard summary counters (R17: the HTTP layer only maps the result)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Literal, Protocol
from uuid import UUID


class DashboardSection(StrEnum):
    """Counter groups; each is only computed when the caller may read that data."""

    ALERTS = "alerts"
    CASES = "cases"
    HOLDS = "holds"
    PAYMENTS = "payments"
    TRACES = "traces"


@dataclass(frozen=True, slots=True)
class DashboardCounts:
    open_alerts: int = 0
    open_cases: int = 0
    proposed_holds: int = 0
    approved_holds: int = 0
    review_decisions: int = 0
    active_traces: int = 0
    quarantined_evidence: int = 0
    mode: Literal["live", "demo", "in_memory"] = "live"


class DashboardRepository(Protocol):
    async def summarize(self, *, tenant_id: UUID, sections: frozenset[DashboardSection]) -> DashboardCounts:
        """Count open work for ``tenant_id``; sections not in ``sections`` stay 0."""
        ...
