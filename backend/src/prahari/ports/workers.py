"""Ports and DTOs for Postgres job queue, transactional outbox relay, and scheduled sweepers."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from prahari.domain.enums import JobStatus


@dataclass(frozen=True, slots=True)
class JobRecord:
    """Queued or claimed background job row from `prahari.jobs`."""

    id: UUID
    tenant_id: UUID | None
    kind: str
    payload: dict[str, Any]
    status: JobStatus
    priority: int
    run_at: datetime
    attempts: int
    max_attempts: int
    locked_by: str | None
    locked_until: datetime | None
    last_error: str | None
    dedupe_key: str | None
    created_at: datetime
    finished_at: datetime | None


@dataclass(frozen=True, slots=True)
class EnqueueJobCmd:
    """Parameters for inserting a background job with optional deduplication."""

    id: UUID
    tenant_id: UUID | None
    kind: str
    payload: dict[str, Any]
    run_at: datetime
    created_at: datetime
    priority: int = 5
    max_attempts: int = 5
    dedupe_key: str | None = None


@dataclass(frozen=True, slots=True)
class OutboxEventRecord:
    """Transactional outbox row awaiting relay."""

    id: UUID
    tenant_id: UUID | None
    topic: str
    payload: dict[str, Any]
    occurred_at: datetime
    published_at: datetime | None
    attempts: int


@dataclass(frozen=True, slots=True)
class TickSummary:
    """Execution counters produced by one scheduler/worker tick pass."""

    reclaimed_leases: int
    outbox_relayed: int
    payments_swept: int
    jobs_claimed: int
    jobs_succeeded: int
    jobs_retried: int
    jobs_dead: int


class JobQueueRepository(Protocol):
    """Port implemented by PostgresJobQueueRepository and InMemoryJobQueueRepository."""

    async def enqueue_job(self, cmd: EnqueueJobCmd) -> bool:
        """Insert a job (no-op returning False if `dedupe_key` already exists)."""
        ...

    async def claim_jobs(
        self,
        *,
        worker_id: str,
        limit: int,
        now: datetime,
        lease_seconds: int = 60,
    ) -> list[JobRecord]:
        """Claim up to `limit` due QUEUED jobs via FOR UPDATE SKIP LOCKED."""
        ...

    async def reclaim_expired_leases(self, *, now: datetime) -> int:
        """Reset RUNNING jobs whose lease expired back to QUEUED."""
        ...

    async def mark_job_succeeded(self, *, job_id: UUID, now: datetime) -> None:
        """Transition claimed job to SUCCEEDED."""
        ...

    async def mark_job_failed(
        self,
        *,
        job_id: UUID,
        next_run_at: datetime | None,
        terminal_dead: bool,
        error: str,
        now: datetime,
    ) -> JobStatus:
        """Schedule retry backoff or move job to DEAD after max_attempts."""
        ...

    async def relay_outbox(
        self,
        *,
        batch_size: int,
        subscribers: Mapping[str, Sequence[str]],
        now: datetime,
    ) -> int:
        """Relay unpublished outbox rows into deduplicated jobs and mark `published_at`."""
        ...

    async def sweep_due_payments(self, *, now: datetime) -> int:
        """Advance overdue DELAYED / AWAITING_TRUSTED_CONFIRMATION payments with effective_at = deadline."""
        ...

    async def queue_depth(self) -> int:
        """Count currently QUEUED jobs for observability."""
        ...
