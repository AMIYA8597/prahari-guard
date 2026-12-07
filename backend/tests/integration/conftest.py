"""Integration test fixtures for local Supabase Postgres."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

DEFAULT_TEST_DATABASE_URL = (
    "postgresql+asyncpg://postgres:postgres@127.0.0.1:54322/postgres"  # pragma: allowlist secret
)
ALLOWED_ROLES = frozenset({"postgres", "prahari_api", "prahari_worker", "prahari_readonly"})


@pytest.fixture
def integration_db_url() -> str:
    """Return the integration test Postgres DSN."""
    return os.environ.get("TEST_DATABASE_URL", DEFAULT_TEST_DATABASE_URL)


@pytest.fixture
async def pg_engine(integration_db_url: str) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(integration_db_url, pool_pre_ping=True)
    try:
        yield engine
    finally:
        await engine.dispose()


DbAsFactory = Callable[
    [str, UUID | None, str | None],
    AsyncIterator[AsyncConnection],
]


@pytest.fixture
def db_as(
    pg_engine: AsyncEngine,
) -> Callable[[str, UUID | None, str | None], Any]:
    """Yield an async connection scoped to a role, optional tenant, and optional scope, then roll back."""

    @asynccontextmanager
    async def _open(
        role: str,
        tenant: UUID | None = None,
        scope: str | None = None,
    ) -> AsyncIterator[AsyncConnection]:
        if role not in ALLOWED_ROLES:
            msg = f"Unexpected test DB role: {role!r}"
            raise ValueError(msg)

        async with pg_engine.connect() as conn:
            tx = await conn.begin()
            try:
                if role != "postgres":
                    await conn.execute(text(f"set local role {role}"))
                await conn.execute(
                    text("select set_config('app.tenant_id', :tid, true)"),
                    {"tid": str(tenant) if tenant is not None else ""},
                )
                await conn.execute(
                    text("select set_config('app.scope', :scope, true)"),
                    {"scope": scope or "tenant"},
                )
                yield conn
            finally:
                await tx.rollback()

    return _open
