"""The retention purge sweeper runs at most once per configured interval (P2 item 19)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import cast

from prahari.adapters.db.repositories.retention_repo import PostgresRetentionPurger, PurgeResult
from prahari.workers.bootstrap import throttled_sweeper

NOW = datetime(2026, 12, 12, 0, 0, tzinfo=UTC)


class _CountingPurger:
    def __init__(self) -> None:
        self.calls: list[datetime] = []

    async def purge(self, *, now: datetime) -> PurgeResult:
        self.calls.append(now)
        return PurgeResult(jobs=2, outbox=1, idempotency_keys=0, request_nonces=3, revoked_tokens=0)


async def test_purge_is_throttled_to_the_interval() -> None:
    fake = _CountingPurger()
    sweep = throttled_sweeper(cast(PostgresRetentionPurger, fake), interval=timedelta(hours=1))
    assert await sweep(NOW) == 6
    assert await sweep(NOW + timedelta(minutes=59)) == 0
    assert await sweep(NOW + timedelta(minutes=61)) == 6
    assert fake.calls == [NOW, NOW + timedelta(minutes=61)]
