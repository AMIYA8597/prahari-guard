"""Retention purge on real Postgres as the least-privilege `prahari_worker` role (P2 item 19)."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from prahari.adapters.db.repositories.retention_repo import PostgresRetentionPurger, RetentionPolicy
from prahari.adapters.db.uow import platform_tx, tenant_tx
from prahari.core.ids import new_id

NOW = datetime(2026, 12, 12, 0, 0, tzinfo=UTC)


@pytest.mark.integration
async def test_purge_removes_only_expired_operational_rows() -> None:
    worker_url = os.environ.get("WORKER_DATABASE_URL")
    admin_url = os.environ.get("TEST_DATABASE_URL")
    if not worker_url or not admin_url:
        pytest.skip("WORKER_DATABASE_URL and TEST_DATABASE_URL required")
    admin = create_async_engine(admin_url)
    worker = create_async_engine(worker_url)
    tid = uuid4()
    old, fresh = NOW - timedelta(days=30), NOW - timedelta(hours=1)
    ids = {k: new_id() for k in ("job_old", "job_new", "job_queued", "ob_old", "ob_new", "ob_unpub")}
    client = uuid4()
    try:
        async with platform_tx(admin) as conn:
            await conn.execute(
                text(
                    "INSERT INTO prahari.tenants(id, code, name, kind, created_at) "
                    "VALUES (:id, :code, :code, 'BANK', :now)"
                ),
                {"id": tid, "code": f"RP_{tid.hex[-8:].upper()}", "now": NOW},
            )
            for key, status, finished in (
                ("job_old", "SUCCEEDED", old),
                ("job_new", "DEAD", fresh),
                ("job_queued", "QUEUED", None),
            ):
                await conn.execute(
                    text(
                        "INSERT INTO prahari.jobs(id, tenant_id, kind, payload, status, run_at, created_at, "
                        "finished_at) VALUES (:id, NULL, 'test.retention', '{}'::jsonb, :st, :at, :at, :fin)"
                    ),
                    {"id": ids[key], "st": status, "at": old, "fin": finished},
                )
            for key, published in (("ob_old", old), ("ob_new", fresh), ("ob_unpub", None)):
                await conn.execute(
                    text(
                        "INSERT INTO prahari.outbox(id, tenant_id, topic, payload, occurred_at, "
                        "published_at, attempts) "
                        "VALUES (:id, NULL, 'test.retention', '{}'::jsonb, :at, :pub, 0)"
                    ),
                    {"id": ids[key], "at": old, "pub": published},
                )
            for nonce, seen in ((f"old-{client.hex}"[:40], old), (f"new-{client.hex}"[:40], fresh)):
                await conn.execute(
                    text(
                        "INSERT INTO prahari.request_nonces(api_client_id, nonce, seen_at) "
                        "VALUES (:c, :n, :s)"
                    ),
                    {"c": client, "n": nonce, "s": seen},
                )
            for tok, exp in (
                (f"rt-old-{client.hex}", old),
                (f"rt-new-{client.hex}", NOW + timedelta(days=1)),
            ):
                await conn.execute(
                    text("INSERT INTO prahari.revoked_tokens(token_id, expires_at) VALUES (:t, :e)"),
                    {"t": tok, "e": exp},
                )
        async with tenant_tx(admin, tid) as conn:
            for key, exp in (("idem-old-0001", old), ("idem-new-0001", NOW + timedelta(hours=2))):
                await conn.execute(
                    text(
                        "INSERT INTO prahari.idempotency_keys(tenant_id, principal_id, key, method, path, "
                        "request_hash, status, created_at, expires_at) VALUES (:t, 'p', :k, 'POST', '/x', "
                        ":h, 'COMPLETED', :c, :e)"
                    ),
                    {"t": tid, "k": key, "h": b"\x01", "c": old, "e": exp},
                )

        purger = PostgresRetentionPurger(
            worker, RetentionPolicy(jobs_days=14, outbox_days=7, nonce_hours=24, batch_size=10_000)
        )
        result = await purger.purge(now=NOW)
        assert result.jobs >= 1
        assert result.outbox >= 1
        assert result.idempotency_keys >= 1
        assert result.request_nonces >= 1
        assert result.revoked_tokens >= 1

        async with platform_tx(admin) as conn:
            jobs = set(
                (
                    await conn.execute(text("SELECT id FROM prahari.jobs WHERE kind = 'test.retention'"))
                ).scalars()
            )
            outbox = set(
                (
                    await conn.execute(text("SELECT id FROM prahari.outbox WHERE topic = 'test.retention'"))
                ).scalars()
            )
            nonces = set(
                (
                    await conn.execute(
                        text("SELECT nonce FROM prahari.request_nonces WHERE api_client_id = :c"),
                        {"c": client},
                    )
                ).scalars()
            )
            tokens = set(
                (
                    await conn.execute(
                        text("SELECT token_id FROM prahari.revoked_tokens WHERE token_id LIKE :p"),
                        {"p": f"rt-%-{client.hex}"},
                    )
                ).scalars()
            )
        async with tenant_tx(admin, tid) as conn:
            keys = set(
                (
                    await conn.execute(
                        text("SELECT key FROM prahari.idempotency_keys WHERE tenant_id = :t"), {"t": tid}
                    )
                ).scalars()
            )
        mine = set(ids.values())  # earlier runs of this test leave their kept rows behind
        assert jobs & mine == {ids["job_new"], ids["job_queued"]}
        assert outbox & mine == {ids["ob_new"], ids["ob_unpub"]}
        assert nonces == {f"new-{client.hex}"[:40]}
        assert tokens == {f"rt-new-{client.hex}"}
        assert keys == {"idem-new-0001"}
    finally:
        await worker.dispose()
        await admin.dispose()
