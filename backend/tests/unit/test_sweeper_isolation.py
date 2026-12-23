"""P2 item 17: sweepers isolate failures per tenant and share the per-tick budget fairly."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from prahari.adapters.db.repositories import holds_repo as holds_mod
from prahari.adapters.db.repositories import workers_repo as workers_mod
from prahari.core.crypto import AesGcmKeyring
from tests.conftest import make_test_settings

NOW = datetime(2026, 12, 12, 6, 0, tzinfo=UTC)


class _Result:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def all(self) -> list[Any]:
        return self._rows

    def scalars(self) -> _Result:
        return _Result([r.id for r in self._rows])


def _fake_platform_tx(tenant_ids: list[UUID]) -> Any:
    rows = [SimpleNamespace(id=t) for t in tenant_ids]

    class _Conn:
        async def execute(self, _stmt: object) -> _Result:
            return _Result(rows)

    @asynccontextmanager
    async def _tx(_engine: object) -> AsyncIterator[_Conn]:
        yield _Conn()

    return _tx


def _holds_repo() -> holds_mod.PostgresHoldsRepository:
    s = make_test_settings()
    return holds_mod.PostgresHoldsRepository(
        engine=cast(AsyncEngine, object()),
        keyring=AesGcmKeyring(s.pii_keys, s.PII_ACTIVE_KID),
        cursor_signing_key=s.cursor_signing_key_bytes,
    )


async def test_hold_sweep_gives_each_tenant_a_fair_share_and_survives_a_failing_tenant(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenants = [uuid4(), uuid4(), uuid4()]
    monkeypatch.setattr(holds_mod, "platform_tx", _fake_platform_tx(tenants))
    repo = _holds_repo()
    calls: list[tuple[UUID, int]] = []

    async def _tenant(tenant_id: UUID, *, limit: int, **_: object) -> int:
        calls.append((tenant_id, limit))
        if tenant_id == tenants[1]:
            raise RuntimeError("tenant 2 is broken")
        return limit  # pretend every slot found a due hold

    monkeypatch.setattr(repo, "_sweep_tenant_holds", _tenant)
    processed = await repo.sweep_due_holds(now=NOW, limit=10)

    # ceil(10 / 3) = 4 per tenant, so no tenant can take the whole budget; the broken
    # tenant is logged and skipped without stopping the one after it.
    assert calls == [(tenants[0], 4), (tenants[1], 4), (tenants[2], 4)]
    assert processed == 4 + 4


async def test_hold_sweep_stops_at_the_global_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    tenants = [uuid4() for _ in range(5)]
    monkeypatch.setattr(holds_mod, "platform_tx", _fake_platform_tx(tenants))
    repo = _holds_repo()
    seen: list[int] = []

    async def _tenant(_tenant_id: UUID, *, limit: int, **_: object) -> int:
        seen.append(limit)
        return limit

    monkeypatch.setattr(repo, "_sweep_tenant_holds", _tenant)
    assert await repo.sweep_due_holds(now=NOW, limit=3) == 3
    assert seen == [1, 1, 1]


async def test_payment_sweep_continues_past_a_failing_tenant(monkeypatch: pytest.MonkeyPatch) -> None:
    tenants = [uuid4(), uuid4(), uuid4()]
    monkeypatch.setattr(workers_mod, "platform_tx", _fake_platform_tx(tenants))
    repo = workers_mod.PostgresJobQueueRepository(cast(AsyncEngine, object()))
    visited: list[UUID] = []

    async def _tenant(tid: UUID, _now: datetime) -> int:
        visited.append(tid)
        if tid == tenants[0]:
            raise RuntimeError("tenant 1 is broken")
        return 2

    monkeypatch.setattr(repo, "_sweep_tenant_payments", _tenant)
    assert await repo.sweep_due_payments(now=NOW) == 4
    assert visited == tenants
