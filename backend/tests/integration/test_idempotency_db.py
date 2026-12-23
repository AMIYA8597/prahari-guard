"""Real-Postgres regression: idempotency keys never stay IN_PROGRESS forever (P0 item 7).

Runs the store as the least-privilege `prahari_api` role so the grants are exercised too.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from prahari.adapters.db.repositories.idempotency_repo import PostgresIdempotencyStore
from prahari.ports.auth import IdempotencyAcquireCmd, IdempotencyKeyRef


def _cmd(tenant_id: object, now: datetime, body_hash: bytes, *, lease_s: int = 120) -> IdempotencyAcquireCmd:
    return IdempotencyAcquireCmd(
        tenant_id=tenant_id,  # type: ignore[arg-type]  # UUID from uuid4()
        principal_id="api:c1",
        key="idem-key-0001",
        method="POST",
        path="/v1/payments/score",
        request_hash=body_hash,
        now=now,
        expires_at=now + timedelta(hours=24),
        in_progress_stale_before=now - timedelta(seconds=lease_s),
    )


def _ref(tenant_id: object, body_hash: bytes) -> IdempotencyKeyRef:
    return IdempotencyKeyRef(tenant_id, "api:c1", "idem-key-0001", body_hash)  # type: ignore[arg-type]  # UUID


@pytest.mark.integration
async def test_idempotency_release_and_stale_takeover_as_api_role() -> None:
    admin_url = os.environ.get("TEST_DATABASE_URL")
    api_url = os.environ.get("DATABASE_URL")
    if not admin_url or not api_url:
        pytest.skip("TEST_DATABASE_URL and DATABASE_URL (prahari_api) required")
    admin = create_async_engine(admin_url)
    api = create_async_engine(api_url)
    tid = uuid4()
    now = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
    try:
        async with admin.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO prahari.tenants(id, code, name, kind, bank_code, created_at) "
                    "VALUES (:id, :code, :code, 'BANK', NULL, :now)"
                ),
                {"id": tid, "code": f"ID_{tid.hex[-8:].upper()}", "now": now},
            )
        store = PostgresIdempotencyStore(api)
        h1, h2 = b"\x01" * 32, b"\x02" * 32

        assert (await store.acquire(_cmd(tid, now, h1))).outcome == "ACQUIRED"
        # Concurrent duplicate while the first request is still running.
        assert (await store.acquire(_cmd(tid, now + timedelta(seconds=1), h1))).outcome == "IN_PROGRESS"

        # Handler failed: the key is released and the retry runs.
        await store.release(_ref(tid, h1), now=now)
        assert (await store.acquire(_cmd(tid, now + timedelta(seconds=2), h1))).outcome == "ACQUIRED"

        # Process crashed (no release): blocked within the lease, taken over after it.
        assert (await store.acquire(_cmd(tid, now + timedelta(seconds=60), h1))).outcome == "IN_PROGRESS"
        later = now + timedelta(seconds=200)
        assert (await store.acquire(_cmd(tid, later, h1))).outcome == "ACQUIRED"
        # A second retry at the same instant sees the refreshed lease and is rejected.
        assert (await store.acquire(_cmd(tid, later, h1))).outcome == "IN_PROGRESS"
        # A different body never takes over an abandoned key, even after the lease.
        h_other = b"" * 32
        far = later + timedelta(seconds=400)
        assert (await store.acquire(_cmd(tid, far, h_other))).outcome == "CONFLICT"
        # Nor can a handler for another body complete or free the live key.
        await store.complete(_ref(tid, h_other), response_status=200, response_body={"hijacked": True})
        await store.release(_ref(tid, h_other), now=far)

        # Completed keys replay, and a different body under the same key conflicts.
        await store.complete(_ref(tid, h1), response_status=201, response_body={"ok": True})
        replay = await store.acquire(_cmd(tid, later + timedelta(seconds=500), h1))
        assert replay.outcome == "REPLAY"
        assert replay.response_body == {"ok": True}
        assert (await store.acquire(_cmd(tid, later + timedelta(seconds=500), h2))).outcome == "CONFLICT"
        # A completed key is never taken over before it expires, however old.
        assert (await store.acquire(_cmd(tid, later + timedelta(hours=1), h1))).outcome == "REPLAY"
    finally:
        await api.dispose()
        await admin.dispose()
