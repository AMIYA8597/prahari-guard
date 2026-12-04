"""Pure domain rules for mule alerting, deduplication, SLA priority, and case lifecycle (S8.8)."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Final
from uuid import UUID

from prahari.core.errors import InvalidStateTransitionError, ValidationError
from prahari.core.timeutil import date_ist
from prahari.domain.enums import AlertKind, AlertSeverity, CaseStatus

TERMINAL_CASE_STATUSES: Final[frozenset[CaseStatus]] = frozenset(
    {
        CaseStatus.CLOSED_CONFIRMED,
        CaseStatus.CLOSED_FALSE_POSITIVE,
        CaseStatus.CLOSED_NO_ACTION,
    }
)

_PRIORITY_BY_SEVERITY: Final[dict[AlertSeverity, int]] = {
    AlertSeverity.CRITICAL: 1,
    AlertSeverity.HIGH: 2,
    AlertSeverity.MEDIUM: 3,
    AlertSeverity.LOW: 4,
}

_SLA_HOURS_BY_PRIORITY: Final[dict[int, int]] = {
    1: 2,
    2: 8,
    3: 24,
    4: 72,
}


def alert_dedupe_key(*, kind: AlertKind, subject_id: UUID, at: datetime) -> str:
    """Build deterministic S8.8 daily IST dedupe key `<kind>:<subject_id>:<YYYY-MM-DD>`."""
    ist_day = date_ist(at).isoformat()
    return f"{kind.value}:{subject_id}:{ist_day}"


def severity_to_priority(severity: AlertSeverity) -> int:
    """Map AlertSeverity to integer priority (`CRITICAL`=1 .. `LOW`=4)."""
    return _PRIORITY_BY_SEVERITY[severity]


def case_sla_due(*, priority: int, opened_at: datetime) -> datetime:
    """Compute SLA deadline from priority (P1: 2h, P2: 8h, P3: 24h, P4: 72h)."""
    hours = _SLA_HOURS_BY_PRIORITY.get(priority, 72)
    return opened_at + timedelta(hours=hours)


def classify_mule_alert_severity(score: float) -> AlertSeverity | None:
    """Map mule model score to AlertSeverity or None below alerting threshold."""
    if score >= 0.85:  # noqa: PLR2004
        return AlertSeverity.CRITICAL
    if score >= 0.70:  # noqa: PLR2004
        return AlertSeverity.HIGH
    if score >= 0.55:  # noqa: PLR2004
        return AlertSeverity.MEDIUM
    return None


def ensure_case_open(status: CaseStatus) -> None:
    """Reject mutations against terminal case statuses with 409."""
    if status in TERMINAL_CASE_STATUSES:
        msg = f"Case is already closed in terminal status {status}"
        raise InvalidStateTransitionError(msg)


def validate_case_closure_status(target: CaseStatus) -> CaseStatus:
    """Ensure target closure status is one of the terminal CLOSED_* statuses."""
    if target not in TERMINAL_CASE_STATUSES:
        msg = f"Case closure requires a terminal CLOSED_* status, got {target}"
        raise ValidationError(msg)
    return target
