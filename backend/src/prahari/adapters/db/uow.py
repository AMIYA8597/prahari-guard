"""Transaction-scoped Unit of Work context managers enforcing Postgres RLS settings."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine


@asynccontextmanager
async def _scoped_tx(
    engine: AsyncEngine,
    *,
    scope: str,
    tenant_id: UUID | None = None,
) -> AsyncIterator[AsyncConnection]:
    async with engine.begin() as conn:
        await conn.execute(
            text("select set_config('app.tenant_id', :tid, true)"),
            {"tid": str(tenant_id) if tenant_id is not None else ""},
        )
        await conn.execute(
            text("select set_config('app.scope', :scope, true)"),
            {"scope": scope},
        )
        yield conn


@asynccontextmanager
async def tenant_tx(engine: AsyncEngine, tenant_id: UUID) -> AsyncIterator[AsyncConnection]:
    """Open a transaction scoped to a single tenant."""
    async with _scoped_tx(engine, scope="tenant", tenant_id=tenant_id) as conn:
        yield conn


@asynccontextmanager
async def network_tx(engine: AsyncEngine) -> AsyncIterator[AsyncConnection]:
    """Open a transaction in cross-bank network scope (trace jobs)."""
    async with _scoped_tx(engine, scope="network") as conn:
        yield conn


@asynccontextmanager
async def consortium_tx(
    engine: AsyncEngine,
    tenant_id: UUID | None = None,
) -> AsyncIterator[AsyncConnection]:
    """Open a transaction in consortium hub scope (optionally bound to acting tenant)."""
    async with _scoped_tx(engine, scope="consortium", tenant_id=tenant_id) as conn:
        yield conn


@asynccontextmanager
async def platform_tx(engine: AsyncEngine) -> AsyncIterator[AsyncConnection]:
    """Open a transaction in platform operator scope."""
    async with _scoped_tx(engine, scope="platform") as conn:
        yield conn


@asynccontextmanager
async def system_tx(engine: AsyncEngine) -> AsyncIterator[AsyncConnection]:
    """Open an unscoped system transaction (queue polling, health checks, pre-tenant lookups)."""
    async with _scoped_tx(engine, scope="tenant", tenant_id=None) as conn:
        yield conn
