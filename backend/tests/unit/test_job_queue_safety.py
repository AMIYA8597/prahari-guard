"""Job queue safety (P0 item 9, P2 item 17): no double completion, bounded retries, isolated sweepers."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from prahari.core.clock import MutableClock
from prahari.core.ids import new_id
from prahari.domain.enums import JobStatus
from prahari.ports.workers import EnqueueJobCmd, JobRecord
from prahari.workers.runtime import WorkerRuntime
from tests.factories.workers_fakes import InMemoryJobQueueRepository

NOW = datetime(2026, 12, 5, 10, 0, tzinfo=UTC)


async def _enqueue(repo: InMemoryJobQueueRepository, *, kind: str = "k", max_attempts: int = 5) -> object:
    jid = new_id()
    await repo.enqueue_job(
        EnqueueJobCmd(
            id=jid,
            tenant_id=uuid4(),
            kind=kind,
            payload={},
            run_at=NOW,
            created_at=NOW,
            max_attempts=max_attempts,
        )
    )
    return jid


async def test_reclaimed_job_cannot_be_finished_by_the_old_worker() -> None:
    repo = InMemoryJobQueueRepository()
    jid = await _enqueue(repo)
    (job,) = await repo.claim_jobs(worker_id="w1", limit=1, now=NOW, lease_seconds=60)
    later = NOW + timedelta(seconds=61)
    assert await repo.reclaim_expired_leases(now=later) == 1
    (again,) = await repo.claim_jobs(worker_id="w2", limit=1, now=later, lease_seconds=60)
    assert again.id == job.id

    # The slow first worker finishes afterwards: its writes are rejected.
    assert await repo.mark_job_succeeded(job_id=job.id, worker_id="w1", now=later) is False
    assert (
        await repo.mark_job_failed(job_id=job.id, worker_id="w1", next_run_at=None, error="x", now=later)
        is None
    )
    assert repo.jobs[jid].status is JobStatus.RUNNING  # type: ignore[index]  # UUID key
    assert await repo.mark_job_succeeded(job_id=job.id, worker_id="w2", now=later) is True


async def test_crashed_job_on_final_attempt_goes_dead_instead_of_retrying_forever() -> None:
    repo = InMemoryJobQueueRepository()
    jid = await _enqueue(repo, max_attempts=2)
    t = NOW
    for _ in range(2):
        assert len(await repo.claim_jobs(worker_id="w", limit=1, now=t, lease_seconds=60)) == 1
        t += timedelta(seconds=61)
        await repo.reclaim_expired_leases(now=t)
    rec = repo.jobs[jid]  # type: ignore[index]  # UUID key
    assert rec.status is JobStatus.DEAD
    assert rec.last_error is not None
    assert "LeaseExpired" in rec.last_error
    assert await repo.claim_jobs(worker_id="w", limit=1, now=t) == []


async def test_failing_sweeper_does_not_starve_job_processing() -> None:
    repo = InMemoryJobQueueRepository()
    clock = MutableClock(NOW)
    ran: list[str] = []

    async def handler(job: JobRecord) -> None:
        ran.append(job.kind)

    runtime = WorkerRuntime(repo=repo, clock=clock, handlers={"k": handler}, worker_id="w1")

    async def broken_sweeper(_now: datetime) -> int:
        msg = "sweeper bug"
        raise RuntimeError(msg)

    runtime.register_sweeper(broken_sweeper)
    await _enqueue(repo)
    await _enqueue(repo)
    summary = await runtime.tick_once(batch_size=5)
    assert summary.jobs_claimed == 2
    assert summary.jobs_succeeded == 2
    assert ran == ["k", "k"]
