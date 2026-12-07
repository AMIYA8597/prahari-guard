"""Postgres integration tests for Phase B7 FOR UPDATE SKIP LOCKED queue & outbox relay."""

from __future__ import annotations

import asyncio
import os
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from prahari.adapters.db.repositories.workers_repo import PostgresJobQueueRepository
from prahari.adapters.db.uow import platform_tx
from prahari.core.ids import new_id
from prahari.ports.workers import EnqueueJobCmd


@pytest.mark.integration
async def test_postgres_skip_locked_concurrent_claim_and_outbox_relay() -> None:
    """Assert two concurrent workers never claim the same job via FOR UPDATE SKIP LOCKED."""
    worker_url = os.environ.get("WORKER_DATABASE_URL") or os.environ.get("TEST_DATABASE_URL")
    admin_url = os.environ.get("TEST_DATABASE_URL") or worker_url
    if not worker_url or not admin_url:
        pytest.skip("WORKER_DATABASE_URL required for worker queue integration test")

    admin_engine = create_async_engine(admin_url)
    engine = create_async_engine(worker_url)
    repo = PostgresJobQueueRepository(engine)
    now = datetime(2026, 12, 4, 15, 0, tzinfo=UTC)
    tid = uuid4()

    try:
        async with platform_tx(admin_engine) as conn:
            await conn.execute(
                text(
                    "INSERT INTO prahari.tenants(id, code, name, kind, bank_code, created_at) "
                    "VALUES (:id, :code, 'QueueBank', 'BANK', NULL, :now)"
                ),
                {"id": tid, "code": f"QB_{tid.hex[-8:].upper()}", "now": now},
            )
            await conn.execute(
                text(
                    "INSERT INTO prahari.outbox(id, tenant_id, topic, payload, occurred_at, attempts) "
                    "VALUES (:id, :tid, 'payment.released', '{\"decision_id\":\"d1\"}'::jsonb, :now, 0)"
                ),
                {"id": new_id(), "tid": tid, "now": now},
            )

        for i in range(4):
            await repo.enqueue_job(
                EnqueueJobCmd(
                    id=new_id(),
                    tenant_id=tid,
                    kind="payment.decided.audit",
                    payload={"i": i},
                    run_at=now,
                    created_at=now,
                )
            )

        relayed = await repo.relay_outbox(
            batch_size=50,
            subscribers={"payment.released": ("payment.released.notify",)},
            now=now,
        )
        assert relayed >= 1

        c1, c2 = await asyncio.gather(
            repo.claim_jobs(worker_id="w1", limit=3, now=now),
            repo.claim_jobs(worker_id="w2", limit=3, now=now),
        )
        ids1 = {j.id for j in c1}
        ids2 = {j.id for j in c2}
        assert ids1.isdisjoint(ids2)
    finally:
        await engine.dispose()
        await admin_engine.dispose()
