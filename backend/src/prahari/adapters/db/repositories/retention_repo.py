"""Bounded retention purge of operational tables, run by the worker (P2 item 19).

Only operational rows past their retention are removed: finished jobs, published outbox
events, expired idempotency keys, old request nonces and expired revoked-token entries.
Append-only evidence tables (audit_log, *_events, decisions) are never touched (R11).
Each table is purged in batches of at most ``batch_size`` rows per run so a backlog can
never turn one tick into an unbounded transaction.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import delete, select, tuple_
from sqlalchemy.ext.asyncio import AsyncEngine

from prahari.adapters.db import tables
from prahari.adapters.db.uow import platform_tx, tenant_tx
from prahari.domain.enums import JobStatus


@dataclass(frozen=True, slots=True)
class RetentionPolicy:
    """How long each operational row class is kept after it stops being useful."""

    jobs_days: int
    outbox_days: int
    nonce_hours: int
    batch_size: int


@dataclass(frozen=True, slots=True)
class PurgeResult:
    jobs: int
    outbox: int
    idempotency_keys: int
    request_nonces: int
    revoked_tokens: int

    @property
    def total(self) -> int:
        return self.jobs + self.outbox + self.idempotency_keys + self.request_nonces + self.revoked_tokens


class PostgresRetentionPurger:
    """Deletes expired operational rows as the least-privilege worker role."""

    def __init__(self, engine: AsyncEngine, policy: RetentionPolicy) -> None:
        self._engine = engine
        self._policy = policy

    async def purge(self, *, now: datetime) -> PurgeResult:
        p = self._policy
        n = p.batch_size
        async with platform_tx(self._engine) as conn:
            j = tables.jobs.c
            jobs = (
                await conn.execute(
                    delete(tables.jobs).where(
                        j.id.in_(
                            select(j.id)
                            .where(
                                j.status.in_([JobStatus.SUCCEEDED.value, JobStatus.DEAD.value]),
                                j.finished_at < now - timedelta(days=p.jobs_days),
                            )
                            .limit(n)
                        )
                    )
                )
            ).rowcount
            o = tables.outbox.c
            outbox = (
                await conn.execute(
                    delete(tables.outbox).where(
                        o.id.in_(
                            select(o.id)
                            .where(
                                o.published_at.is_not(None),
                                o.published_at < now - timedelta(days=p.outbox_days),
                            )
                            .limit(n)
                        )
                    )
                )
            ).rowcount
            rn = tables.request_nonces.c
            nonces = (
                await conn.execute(
                    delete(tables.request_nonces).where(
                        tuple_(rn.api_client_id, rn.nonce).in_(
                            select(rn.api_client_id, rn.nonce)
                            .where(rn.seen_at < now - timedelta(hours=p.nonce_hours))
                            .limit(n)
                        )
                    )
                )
            ).rowcount
            rt = tables.revoked_tokens.c
            revoked = (
                await conn.execute(
                    delete(tables.revoked_tokens).where(
                        rt.token_id.in_(select(rt.token_id).where(rt.expires_at < now).limit(n))
                    )
                )
            ).rowcount
            tenant_ids = list((await conn.execute(select(tables.tenants.c.id))).scalars())

        # idempotency_keys is tenant-RLS scoped, so it is purged tenant by tenant.
        idem = 0
        ik = tables.idempotency_keys.c
        for tid in tenant_ids:
            async with tenant_tx(self._engine, tid) as conn:
                idem += (
                    await conn.execute(
                        delete(tables.idempotency_keys).where(
                            tuple_(ik.tenant_id, ik.principal_id, ik.key).in_(
                                select(ik.tenant_id, ik.principal_id, ik.key)
                                .where(ik.tenant_id == tid, ik.expires_at < now)
                                .limit(n)
                            )
                        )
                    )
                ).rowcount
        return PurgeResult(
            jobs=jobs,
            outbox=outbox,
            idempotency_keys=idem,
            request_nonces=nonces,
            revoked_tokens=revoked,
        )
