"""In-memory JobQueueRepository for Phase B7 unit and API tests."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from prahari.core.ids import new_id
from prahari.domain.enums import ActorType, JobStatus, PaymentState
from prahari.domain.payments import PaymentEvent, PaymentTransitionInput, apply_payment_transition
from prahari.ports.payments import PaymentEventRecord, TransitionDecisionCommand
from prahari.ports.workers import EnqueueJobCmd, JobRecord, OutboxEventRecord
from tests.factories.payments_fakes import InMemoryPaymentsRepository


class InMemoryJobQueueRepository:
    """In-memory fake implementing `JobQueueRepository` with lease & dedupe semantics."""

    def __init__(self, payments_repo: InMemoryPaymentsRepository | None = None) -> None:
        self.jobs: dict[UUID, JobRecord] = {}
        self.dedupe_keys: set[str] = set()
        self.outbox: list[OutboxEventRecord] = []
        self._payments = payments_repo

    def add_outbox_event(
        self,
        *,
        tenant_id: UUID | None,
        topic: str,
        payload: dict[str, Any],
        occurred_at: datetime,
    ) -> OutboxEventRecord:
        ev = OutboxEventRecord(
            id=new_id(),
            tenant_id=tenant_id,
            topic=topic,
            payload=payload,
            occurred_at=occurred_at,
            published_at=None,
            attempts=0,
        )
        self.outbox.append(ev)
        return ev

    async def enqueue_job(self, cmd: EnqueueJobCmd) -> bool:
        if cmd.dedupe_key is not None and cmd.dedupe_key in self.dedupe_keys:
            return False
        if cmd.dedupe_key is not None:
            self.dedupe_keys.add(cmd.dedupe_key)
        self.jobs[cmd.id] = JobRecord(
            id=cmd.id,
            tenant_id=cmd.tenant_id,
            kind=cmd.kind,
            payload=dict(cmd.payload),
            status=JobStatus.QUEUED,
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
        return True

    async def claim_jobs(
        self,
        *,
        worker_id: str,
        limit: int,
        now: datetime,
        lease_seconds: int = 60,
    ) -> list[JobRecord]:
        due = [j for j in self.jobs.values() if j.status is JobStatus.QUEUED and j.run_at <= now]
        due.sort(key=lambda j: (j.priority, j.run_at, j.id))
        claimed: list[JobRecord] = []
        lease_until = now + timedelta(seconds=lease_seconds)
        for j in due[:limit]:
            updated = JobRecord(
                id=j.id,
                tenant_id=j.tenant_id,
                kind=j.kind,
                payload=j.payload,
                status=JobStatus.RUNNING,
                priority=j.priority,
                run_at=j.run_at,
                attempts=j.attempts + 1,
                max_attempts=j.max_attempts,
                locked_by=worker_id,
                locked_until=lease_until,
                last_error=j.last_error,
                dedupe_key=j.dedupe_key,
                created_at=j.created_at,
                finished_at=j.finished_at,
            )
            self.jobs[j.id] = updated
            claimed.append(updated)
        return claimed

    async def reclaim_expired_leases(self, *, now: datetime) -> int:
        reclaimed = 0
        for jid, j in list(self.jobs.items()):
            if j.status is JobStatus.RUNNING and j.locked_until is not None and j.locked_until < now:
                exhausted = j.attempts >= j.max_attempts
                self.jobs[jid] = replace(
                    j,
                    status=JobStatus.DEAD if exhausted else JobStatus.QUEUED,
                    locked_by=None,
                    locked_until=None,
                    last_error=(
                        "LeaseExpired: worker lease expired on the final attempt"
                        if exhausted
                        else j.last_error
                    ),
                    finished_at=now if exhausted else j.finished_at,
                )
                reclaimed += 1
        return reclaimed

    def _held(self, job_id: UUID, worker_id: str) -> JobRecord | None:
        j = self.jobs.get(job_id)
        if j is None or j.status is not JobStatus.RUNNING or j.locked_by != worker_id:
            return None
        return j

    async def mark_job_succeeded(self, *, job_id: UUID, worker_id: str, now: datetime) -> bool:
        j = self._held(job_id, worker_id)
        if j is None:
            return False
        self.jobs[job_id] = replace(
            j, status=JobStatus.SUCCEEDED, locked_by=None, locked_until=None, finished_at=now
        )
        return True

    async def mark_job_failed(
        self,
        *,
        job_id: UUID,
        worker_id: str,
        next_run_at: datetime | None,
        error: str,
        now: datetime,
    ) -> JobStatus | None:
        j = self._held(job_id, worker_id)
        if j is None:
            return None
        next_status = JobStatus.DEAD if next_run_at is None else JobStatus.QUEUED
        self.jobs[job_id] = replace(
            j,
            status=next_status,
            run_at=next_run_at if next_run_at is not None else j.run_at,
            locked_by=None,
            locked_until=None,
            last_error=error,
            finished_at=now if next_status is JobStatus.DEAD else None,
        )
        return next_status

    async def relay_outbox(
        self,
        *,
        batch_size: int,
        subscribers: Mapping[str, Sequence[str]],
        now: datetime,
    ) -> int:
        pending = [e for e in self.outbox if e.published_at is None]
        pending.sort(key=lambda e: e.occurred_at)
        relayed = 0
        for ev in pending[:batch_size]:
            for kind in subscribers.get(ev.topic, ()):
                await self.enqueue_job(
                    EnqueueJobCmd(
                        id=new_id(),
                        tenant_id=ev.tenant_id,
                        kind=kind,
                        payload={"topic": ev.topic, **ev.payload},
                        run_at=now,
                        created_at=now,
                        dedupe_key=f"{ev.id}:{kind}",
                    )
                )
            idx = self.outbox.index(ev)
            self.outbox[idx] = OutboxEventRecord(
                id=ev.id,
                tenant_id=ev.tenant_id,
                topic=ev.topic,
                payload=ev.payload,
                occurred_at=ev.occurred_at,
                published_at=now,
                attempts=ev.attempts,
            )
            relayed += 1
        return relayed

    async def sweep_due_payments(self, *, now: datetime) -> int:
        if self._payments is None:
            return 0

        swept = 0
        for (tid, did), dec in list(self._payments.decisions.items()):
            if dec.state not in (
                PaymentState.DELAYED,
                PaymentState.AWAITING_TRUSTED_CONFIRMATION,
                PaymentState.UNDER_REVIEW,
            ):
                continue
            if dec.next_deadline_at is None or dec.next_deadline_at > now:
                continue
            deadline_at = dec.next_deadline_at
            ev = (
                PaymentEvent.DEADLINE_RELEASE
                if dec.state is PaymentState.DELAYED
                else PaymentEvent.DEADLINE_EXPIRE
            )
            tr = apply_payment_transition(
                PaymentTransitionInput(
                    current_state=dec.state,
                    event=ev,
                    now=now,
                    release_at=dec.release_at,
                    confirm_expires_at=dec.confirm_expires_at,
                    has_delay_obligation=("DELAY" in dec.obligations),
                    review_due_at=dec.next_deadline_at,
                )
            )
            topic = "payment.released" if tr.to_state is PaymentState.APPROVED else "payment.expired"
            await self._payments.transition_decision(
                TransitionDecisionCommand(
                    tenant_id=tid,
                    decision_id=did,
                    expected_version=dec.version,
                    to_state=tr.to_state,
                    state_changed_at=deadline_at,
                    release_at=tr.release_at,
                    confirm_expires_at=tr.confirm_expires_at,
                    next_deadline_at=tr.next_deadline_at,
                    event_record=PaymentEventRecord(
                        id=new_id(),
                        tenant_id=tid,
                        decision_id=did,
                        from_state=tr.from_state,
                        to_state=tr.to_state,
                        event=ev.value,
                        actor_type=ActorType.SYSTEM,
                        actor_id="sweeper",
                        effective_at=deadline_at,
                        recorded_at=now,
                        details={"lag_seconds": round((now - deadline_at).total_seconds(), 2)},
                    ),
                    outbox_topic=topic,
                    outbox_payload={"decision_id": str(did), "state": tr.to_state.value},
                    request_id=None,
                )
            )
            swept += 1
        return swept

    async def queue_depth(self) -> int:
        return sum(1 for j in self.jobs.values() if j.status is JobStatus.QUEUED)
