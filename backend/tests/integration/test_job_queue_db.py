"""Real-Postgres job queue safety as the `prahari_worker` role (P0 item 9)."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from prahari.adapters.db.repositories.workers_repo import PostgresJobQueueRepository
from prahari.core.ids import new_id
from prahari.domain.enums import JobStatus
from prahari.ports.workers import EnqueueJobCmd


@pytest.mark.integration
async def test_lease_ownership_and_exhausted_reclaim_on_postgres() -> None:
    worker_url = os.environ.get("WORKER_DATABASE_URL")
    if not worker_url:
        pytest.skip("WORKER_DATABASE_URL (prahari_worker) required")
    engine = create_async_engine(worker_url)
    repo = PostgresJobQueueRepository(engine)
    # Far-future run_at keeps these jobs out of other tests' claims.
    now = datetime(2099, 1, 1, 0, 0, tzinfo=UTC)
    kind = f"test.queue.{new_id().hex[:8]}"
    try:
        ok_id, dying_id = new_id(), new_id()
        for jid, attempts in ((ok_id, 5), (dying_id, 1)):
            assert await repo.enqueue_job(
                EnqueueJobCmd(
                    id=jid,
                    tenant_id=None,
                    kind=kind,
                    payload={},
                    run_at=now,
                    created_at=now,
                    max_attempts=attempts,
                )
            )

        first = [
            j
            for j in await repo.claim_jobs(worker_id="w1", limit=10_000, now=now, lease_seconds=60)
            if j.kind == kind
        ]
        assert {j.id for j in first} == {ok_id, dying_id}

        later = now + timedelta(seconds=61)
        assert await repo.reclaim_expired_leases(now=later) >= 2
        again = await repo.claim_jobs(worker_id="w2", limit=10_000, now=later, lease_seconds=60)
        assert [j.id for j in again if j.kind == kind] == [ok_id]

        # The old holder cannot complete or fail a job it no longer holds.
        assert await repo.mark_job_succeeded(job_id=ok_id, worker_id="w1", now=later) is False
        assert (
            await repo.mark_job_failed(job_id=ok_id, worker_id="w1", next_run_at=None, error="x", now=later)
            is None
        )
        assert await repo.mark_job_succeeded(job_id=ok_id, worker_id="w2", now=later) is True

        async with engine.connect() as conn:
            rows = {
                r.id: r
                for r in (
                    await conn.execute(
                        text("SELECT id, status, last_error FROM prahari.jobs WHERE kind = :k"),
                        {"k": kind},
                    )
                ).all()
            }
        assert rows[ok_id].status == JobStatus.SUCCEEDED.value
        assert rows[dying_id].status == JobStatus.DEAD.value
        assert "LeaseExpired" in rows[dying_id].last_error
    finally:
        await engine.dispose()
