"""Consortium cluster recompute is coalesced across a burst of signals (P2 item 20)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import cast
from uuid import uuid4

from prahari.core.clock import MutableClock
from prahari.core.ids import new_id
from prahari.domain.enums import JobStatus
from prahari.ports.consortium import ConsortiumRepository
from prahari.ports.workers import JobRecord
from prahari.workers.handlers.builtin import WorkerDeps, build_default_handlers

T0 = datetime(2026, 12, 12, 9, 0, tzinfo=UTC)


class _CountingConsortium:
    def __init__(self) -> None:
        self.recomputes: list[datetime] = []

    async def recompute_clusters(self, *, now: datetime) -> int:
        self.recomputes.append(now)
        return 0


def _job(created_at: datetime) -> JobRecord:
    return JobRecord(
        id=new_id(),
        tenant_id=uuid4(),
        kind="consortium.aggregate",
        payload={},
        status=JobStatus.RUNNING,
        priority=5,
        run_at=created_at,
        attempts=1,
        max_attempts=5,
        locked_by="w",
        locked_until=created_at,
        last_error=None,
        dedupe_key=None,
        created_at=created_at,
        finished_at=None,
    )


async def test_burst_of_signals_triggers_one_recompute_and_later_signal_another() -> None:
    clock = MutableClock(T0 + timedelta(seconds=5))
    repo = _CountingConsortium()
    handler = build_default_handlers(
        WorkerDeps(clock=clock, consortium_repo=cast(ConsortiumRepository, repo))
    )["consortium.aggregate"]

    burst = [_job(T0 + timedelta(milliseconds=i)) for i in range(5)]
    for job in burst:
        await handler(job)
    assert repo.recomputes == [T0 + timedelta(seconds=5)]

    # A signal relayed after that recompute started must trigger a fresh one.
    clock.advance(timedelta(seconds=10))
    await handler(_job(T0 + timedelta(seconds=6)))
    assert len(repo.recomputes) == 2
