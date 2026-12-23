"""Monthly partition maintenance for `transactions` and `payment_decisions`.

pg_cron does this on Supabase; standalone Postgres (Compose, CI, self-hosted) has no cron,
so the worker calls the SECURITY DEFINER `prahari.ensure_monthly_partitions` itself.
Without it, inserts start failing ("no partition of relation found") after the last month.
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from prahari.adapters.db.uow import platform_tx

PARTITIONED_TABLES = ("transactions", "payment_decisions")


class PostgresPartitionMaintainer:
    def __init__(self, engine: AsyncEngine, *, months_ahead: int = 2) -> None:
        self._engine = engine
        self._months_ahead = months_ahead

    async def ensure(self) -> int:
        """Create any missing partitions (idempotent). Returns the number of parents checked."""
        async with platform_tx(self._engine) as conn:
            for parent in PARTITIONED_TABLES:
                await conn.execute(
                    text("SELECT prahari.ensure_monthly_partitions(:p, :m)"),
                    {"p": parent, "m": self._months_ahead},
                )
        return len(PARTITIONED_TABLES)
