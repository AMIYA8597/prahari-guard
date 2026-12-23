"""Postgres job queue, transactional outbox relay, and payment deadline sweeper (S9.14, S9.15)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import case, func, insert, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from prahari.adapters.db import tables
from prahari.adapters.db.audit import AuditWriteInput, append_audit_entry
from prahari.adapters.db.uow import platform_tx, tenant_tx
from prahari.core.ids import new_id
from prahari.core.metrics import SWEEPER_LAG_SECONDS
from prahari.domain.enums import ActorType, JobStatus, PaymentState
from prahari.domain.payments import PaymentEvent, PaymentTransitionInput, apply_payment_transition
from prahari.ports.workers import EnqueueJobCmd, JobRecord

_PAYMENT_SWEEP_LIMIT_PER_TENANT = 500
_LOG = structlog.get_logger(__name__)
_JOBS_DEDUPE_WHERE = text("dedupe_key is not null and status in ('QUEUED','RUNNING')")


def _row_to_job(row: Any) -> JobRecord:
    return JobRecord(
        id=row.id,
        tenant_id=row.tenant_id,
        kind=str(row.kind),
        payload=dict(row.payload or {}),
        status=JobStatus(row.status),
        priority=int(row.priority),
        run_at=row.run_at,
        attempts=int(row.attempts),
        max_attempts=int(row.max_attempts),
        locked_by=row.locked_by,
        locked_until=row.locked_until,
        last_error=row.last_error,
        dedupe_key=row.dedupe_key,
        created_at=row.created_at,
        finished_at=row.finished_at,
    )


_LEASE_EXPIRED_ERROR = "LeaseExpired: worker lease expired on the final attempt"


def _held_by(job_id: UUID, worker_id: str) -> tuple[Any, ...]:
    """Predicate for "this worker still holds the job": a reclaimed job is never finished twice."""
    return (
        tables.jobs.c.id == job_id,
        tables.jobs.c.status == JobStatus.RUNNING.value,
        tables.jobs.c.locked_by == worker_id,
    )


class PostgresJobQueueRepository:
    """Worker-role SQLAlchemy Core repository for `jobs`, `outbox`, and deadline sweeps."""

    def __init__(self, worker_engine: AsyncEngine) -> None:
        self._engine = worker_engine

    async def enqueue_job(self, cmd: EnqueueJobCmd) -> bool:
        """Insert a queued job respecting optional unique `dedupe_key`."""
        stmt = pg_insert(tables.jobs).values(
            id=cmd.id,
            tenant_id=cmd.tenant_id,
            kind=cmd.kind,
            payload=cmd.payload,
            status=JobStatus.QUEUED.value,
            priority=cmd.priority,
            run_at=cmd.run_at,
            attempts=0,
            max_attempts=cmd.max_attempts,
            locked_by=None,
            locked_until=None,
            last_error=None,
            dedupe_key=cmd.dedupe_key,
            created_at=cmd.created_at,
            finished_at=None,
        )
        if cmd.dedupe_key is not None:
            stmt = stmt.on_conflict_do_nothing(
                index_elements=[tables.jobs.c.dedupe_key],
                index_where=_JOBS_DEDUPE_WHERE,
            )
        ret_stmt = stmt.returning(tables.jobs.c.id)

        async with platform_tx(self._engine) as conn:
            row = (await conn.execute(ret_stmt)).first()
            return row is not None

    async def claim_jobs(
        self,
        *,
        worker_id: str,
        limit: int,
        now: datetime,
        lease_seconds: int = 60,
    ) -> list[JobRecord]:
        """Claim due QUEUED jobs with FOR UPDATE SKIP LOCKED and 60s lease (S9.14)."""
        locked_until = now + timedelta(seconds=lease_seconds)
        sql = text(
            """
            update prahari.jobs j
            set status = 'RUNNING',
                locked_by = :worker_id,
                locked_until = :locked_until,
                attempts = j.attempts + 1
            where j.id in (
                select id from prahari.jobs
                where status = 'QUEUED' and run_at <= :now
                order by priority asc, run_at asc
                limit :limit
                for update skip locked
            )
            returning j.*
            """
        )
        async with platform_tx(self._engine) as conn:
            rows = (
                await conn.execute(
                    sql,
                    {
                        "worker_id": worker_id,
                        "locked_until": locked_until,
                        "now": now,
                        "limit": limit,
                    },
                )
            ).all()
            return [_row_to_job(r) for r in rows]

    async def reclaim_expired_leases(self, *, now: datetime) -> int:
        """Requeue RUNNING jobs whose lease expired (S9.14).

        `attempts` is incremented at claim time, so a job whose worker died on its last
        attempt is moved to DEAD instead of being retried without bound.
        """
        jobs = tables.jobs.c
        exhausted = jobs.attempts >= jobs.max_attempts
        async with platform_tx(self._engine) as conn:
            res = await conn.execute(
                update(tables.jobs)
                .where(jobs.status == JobStatus.RUNNING.value, jobs.locked_until < now)
                .values(
                    status=case((exhausted, JobStatus.DEAD.value), else_=JobStatus.QUEUED.value),
                    finished_at=case((exhausted, now), else_=jobs.finished_at),
                    last_error=case((exhausted, _LEASE_EXPIRED_ERROR), else_=jobs.last_error),
                    locked_by=None,
                    locked_until=None,
                )
            )
            return int(res.rowcount or 0)

    async def mark_job_succeeded(self, *, job_id: UUID, worker_id: str, now: datetime) -> bool:
        async with platform_tx(self._engine) as conn:
            res = await conn.execute(
                update(tables.jobs)
                .where(*_held_by(job_id, worker_id))
                .values(
                    status=JobStatus.SUCCEEDED.value,
                    locked_by=None,
                    locked_until=None,
                    finished_at=now,
                )
            )
            return bool(res.rowcount)

    async def mark_job_failed(
        self,
        *,
        job_id: UUID,
        worker_id: str,
        next_run_at: datetime | None,
        error: str,
        now: datetime,
    ) -> JobStatus | None:
        next_status = JobStatus.DEAD if next_run_at is None else JobStatus.QUEUED
        values: dict[str, Any] = {
            "status": next_status.value,
            "locked_by": None,
            "locked_until": None,
            "last_error": error,
        }
        if next_status is JobStatus.DEAD:
            values["finished_at"] = now
        elif next_run_at is not None:
            values["run_at"] = next_run_at

        async with platform_tx(self._engine) as conn:
            res = await conn.execute(update(tables.jobs).where(*_held_by(job_id, worker_id)).values(**values))
        return next_status if res.rowcount else None

    async def relay_outbox(
        self,
        *,
        batch_size: int,
        subscribers: Mapping[str, Sequence[str]],
        now: datetime,
    ) -> int:
        """Relay unpublished outbox events into deduplicated jobs (S9.15)."""
        relayed = 0
        sql = text(
            """
            select id, tenant_id, topic, payload, occurred_at
            from prahari.outbox
            where published_at is null
            order by occurred_at asc
            limit :limit
            for update skip locked
            """
        )
        async with platform_tx(self._engine) as conn:
            events = (await conn.execute(sql, {"limit": batch_size})).all()
            if not events:
                return 0
            published_ids: list[UUID] = []
            for ev in events:
                handlers = subscribers.get(str(ev.topic), ())
                for handler_kind in handlers:
                    job_payload = {"topic": str(ev.topic), **dict(ev.payload or {})}
                    stmt = (
                        pg_insert(tables.jobs)
                        .values(
                            id=new_id(),
                            tenant_id=ev.tenant_id,
                            kind=handler_kind,
                            payload=job_payload,
                            status=JobStatus.QUEUED.value,
                            priority=5,
                            run_at=now,
                            attempts=0,
                            max_attempts=5,
                            locked_by=None,
                            locked_until=None,
                            last_error=None,
                            dedupe_key=f"{ev.id}:{handler_kind}",
                            created_at=now,
                            finished_at=None,
                        )
                        .on_conflict_do_nothing(
                            index_elements=[tables.jobs.c.dedupe_key],
                            index_where=_JOBS_DEDUPE_WHERE,
                        )
                    )
                    await conn.execute(stmt)
                published_ids.append(ev.id)
                relayed += 1

            await conn.execute(
                update(tables.outbox).where(tables.outbox.c.id.in_(published_ids)).values(published_at=now)
            )
        return relayed

    async def sweep_due_payments(self, *, now: datetime) -> int:
        """Sweep due DELAYED / AWAITING_TRUSTED_CONFIRMATION / UNDER_REVIEW payments inside per-tenant RLS."""
        async with platform_tx(self._engine) as conn:
            tenant_ids = list(
                (await conn.execute(select(tables.tenants.c.id).where(tables.tenants.c.kind == "BANK")))
                .scalars()
                .all()
            )

        swept_total = 0
        for tid in tenant_ids:
            try:
                swept_total += await self._sweep_tenant_payments(tid, now)
            except Exception:
                # One tenant's failure (e.g. an RLS or connection error) must not starve the rest.
                _LOG.exception("payment_sweep_tenant_failed", tenant_id=str(tid))
        return swept_total

    async def _sweep_tenant_payments(self, tid: UUID, now: datetime) -> int:
        swept = 0
        async with tenant_tx(self._engine, tid) as conn:
            due_rows = (
                await conn.execute(
                    select(tables.payment_decisions)
                    .where(
                        tables.payment_decisions.c.tenant_id == tid,
                        tables.payment_decisions.c.state.in_(
                            [
                                PaymentState.DELAYED.value,
                                PaymentState.AWAITING_TRUSTED_CONFIRMATION.value,
                                PaymentState.UNDER_REVIEW.value,
                            ]
                        ),
                        tables.payment_decisions.c.next_deadline_at.is_not(None),
                        tables.payment_decisions.c.next_deadline_at <= now,
                    )
                    # Bounded per tenant per tick (oldest deadline first) so one tenant's
                    # backlog neither stalls the tick nor starves other tenants; SKIP LOCKED
                    # lets concurrent workers share the backlog without double transitions.
                    .order_by(tables.payment_decisions.c.next_deadline_at.asc())
                    .limit(_PAYMENT_SWEEP_LIMIT_PER_TENANT)
                    .with_for_update(skip_locked=True)
                )
            ).all()
            for row in due_rows:
                try:
                    # Savepoint per row: a bad row is rolled back alone and logged.
                    async with conn.begin_nested():
                        if await _sweep_one_payment(conn, tid=tid, row=row, now=now):
                            swept += 1
                except Exception:
                    _LOG.exception("payment_sweep_row_failed", tenant_id=str(tid), decision_id=str(row.id))
        return swept

    async def queue_depth(self) -> int:
        async with platform_tx(self._engine) as conn:
            return int(
                (
                    await conn.execute(
                        select(func.count())
                        .select_from(tables.jobs)
                        .where(tables.jobs.c.status == JobStatus.QUEUED.value)
                    )
                ).scalar_one()
            )


async def _sweep_one_payment(conn: AsyncConnection, *, tid: UUID, row: Any, now: datetime) -> bool:
    """Apply the deadline transition to one due payment; False if it changed concurrently."""
    cur_state = PaymentState(row.state)
    event = (
        PaymentEvent.DEADLINE_RELEASE if cur_state is PaymentState.DELAYED else PaymentEvent.DEADLINE_EXPIRE
    )
    deadline_at: datetime = row.next_deadline_at
    tr = apply_payment_transition(
        PaymentTransitionInput(
            current_state=cur_state,
            event=event,
            now=now,
            release_at=row.release_at,
            confirm_expires_at=row.confirm_expires_at,
            has_delay_obligation=("DELAY" in (row.obligations or ())),
            review_due_at=row.next_deadline_at,
        )
    )
    upd = await conn.execute(
        update(tables.payment_decisions)
        .where(
            tables.payment_decisions.c.tenant_id == tid,
            tables.payment_decisions.c.id == row.id,
            tables.payment_decisions.c.version == int(row.version),
        )
        .values(
            state=tr.to_state.value,
            state_changed_at=deadline_at,
            release_at=tr.release_at,
            confirm_expires_at=tr.confirm_expires_at,
            next_deadline_at=tr.next_deadline_at,
            version=int(row.version) + 1,
        )
    )
    if (upd.rowcount or 0) == 0:
        return False
    await conn.execute(
        insert(tables.payment_events).values(
            id=new_id(),
            tenant_id=tid,
            decision_id=row.id,
            from_state=tr.from_state.value,
            to_state=tr.to_state.value,
            event=event.value,
            actor_type=ActorType.SYSTEM.value,
            actor_id="sweeper",
            effective_at=deadline_at,
            recorded_at=now,
            details={"lag_seconds": round((now - deadline_at).total_seconds(), 2)},
        )
    )
    topic = "payment.released" if tr.to_state is PaymentState.APPROVED else "payment.expired"
    await conn.execute(
        insert(tables.outbox).values(
            id=new_id(),
            tenant_id=tid,
            topic=topic,
            payload={"decision_id": str(row.id), "state": tr.to_state.value},
            occurred_at=now,
            published_at=None,
            attempts=0,
        )
    )
    await append_audit_entry(
        conn,
        AuditWriteInput(
            tenant_id=tid,
            occurred_at=now,
            actor_type=ActorType.SYSTEM,
            actor_id="sweeper",
            action=f"payment.{event.value}",
            entity_type="PAYMENT_DECISION",
            entity_id=str(row.id),
            request_id=None,
            payload={"effective_at": deadline_at.isoformat(), "to": tr.to_state.value},
        ),
    )
    SWEEPER_LAG_SECONDS.labels(sweeper="payments").observe(max((now - deadline_at).total_seconds(), 0.0))
    return True
