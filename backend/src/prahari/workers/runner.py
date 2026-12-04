"""Background worker loop, outbox relay, lease reclamation, and exponential backoff (S9.14)."""

from __future__ import annotations

import asyncio
import contextlib
import secrets
from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import datetime, timedelta

import structlog

from prahari.core.clock import Clock
from prahari.core.metrics import JOB_LAG_SECONDS, JOB_QUEUE_DEPTH, JOBS_TOTAL
from prahari.domain.enums import JobStatus
from prahari.ports.workers import JobQueueRepository, JobRecord, TickSummary
from prahari.workers.handlers.builtin import TOPIC_SUBSCRIBERS

_LOG = structlog.get_logger(__name__)

_BACKOFF_BASE_SECONDS = 5
_BACKOFF_CAP_SECONDS = 900  # 15 minutes
_JITTER_MILLIS_MIN = 500
_JITTER_MILLIS_MAX = 1500


def compute_backoff_seconds(attempts: int, *, jitter_factor: float | None = None) -> float:
    """Compute bounded exponential backoff `min(900, 5 * 2^attempts) * uniform(0.5, 1.5)` (S9.14)."""
    raw = float(min(_BACKOFF_CAP_SECONDS, _BACKOFF_BASE_SECONDS * (2 ** max(attempts, 1))))
    if jitter_factor is None:
        millis = secrets.randbelow(_JITTER_MILLIS_MAX - _JITTER_MILLIS_MIN + 1) + _JITTER_MILLIS_MIN
        jitter_factor = millis / 1000.0
    return float(raw * jitter_factor)


class WorkerRuntime:
    """Single-tick & continuous polling worker coordinator."""

    def __init__(
        self,
        *,
        repo: JobQueueRepository,
        clock: Clock,
        handlers: Mapping[str, Callable[[JobRecord], Awaitable[None]]],
        worker_id: str = "worker-1",
        subscribers: Mapping[str, Sequence[str]] | None = None,
    ) -> None:
        self._repo = repo
        self._clock = clock
        self._handlers = dict(handlers)
        self._worker_id = worker_id
        self._subscribers = subscribers or TOPIC_SUBSCRIBERS
        self._sweepers: list[Callable[[datetime], Awaitable[int]]] = []

    def register_sweeper(self, fn: Callable[[datetime], Awaitable[int]]) -> None:
        """Register an additional deadline sweeper invoked on every tick."""
        self._sweepers.append(fn)

    def register_handler(self, kind: str, fn: Callable[[JobRecord], Awaitable[None]]) -> None:
        """Register or override a job kind handler."""
        self._handlers[kind] = fn

    async def tick_once(self, *, batch_size: int = 20, lease_seconds: int = 60) -> TickSummary:
        """Execute one full maintenance + job claim cycle (invoked by cron tick or worker loop)."""
        now = self._clock.now()
        reclaimed = await self._repo.reclaim_expired_leases(now=now)
        relayed = await self._repo.relay_outbox(
            batch_size=200,
            subscribers=self._subscribers,
            now=now,
        )
        swept = await self._repo.sweep_due_payments(now=now)
        for sw in self._sweepers:
            await sw(now)
        claimed = await self._repo.claim_jobs(
            worker_id=self._worker_id,
            limit=batch_size,
            now=now,
            lease_seconds=lease_seconds,
        )

        succeeded = 0
        retried = 0
        dead = 0

        for job in claimed:
            lag = max((now - job.run_at).total_seconds(), 0.0)
            JOB_LAG_SECONDS.observe(lag)
            handler = self._handlers.get(job.kind)
            if handler is None:
                err_msg = f"No handler registered for job kind {job.kind!r}"
                status = await self._repo.mark_job_failed(
                    job_id=job.id,
                    next_run_at=None,
                    terminal_dead=True,
                    error=f"LookupError: {err_msg}",
                    now=self._clock.now(),
                )
                JOBS_TOTAL.labels(kind=job.kind, status=status.value).inc()
                dead += 1
                continue
            try:
                await handler(job)
            except Exception as exc:
                terminal_dead = job.attempts >= job.max_attempts
                delay = None if terminal_dead else compute_backoff_seconds(job.attempts)
                next_run = None if delay is None else self._clock.now() + timedelta(seconds=delay)
                status = await self._repo.mark_job_failed(
                    job_id=job.id,
                    next_run_at=next_run,
                    terminal_dead=terminal_dead,
                    error=f"{type(exc).__name__}: {exc}"[:512],
                    now=self._clock.now(),
                )
                JOBS_TOTAL.labels(kind=job.kind, status=status.value).inc()
                if status is JobStatus.DEAD:
                    dead += 1
                    _LOG.error("worker_job_dead", job_id=str(job.id), kind=job.kind, error=str(exc))
                else:
                    retried += 1
                    _LOG.warning("worker_job_retry", job_id=str(job.id), kind=job.kind, attempts=job.attempts)
            else:
                await self._repo.mark_job_succeeded(job_id=job.id, now=self._clock.now())
                JOBS_TOTAL.labels(kind=job.kind, status=JobStatus.SUCCEEDED.value).inc()
                succeeded += 1

        depth = await self._repo.queue_depth()
        JOB_QUEUE_DEPTH.set(depth)

        return TickSummary(
            reclaimed_leases=reclaimed,
            outbox_relayed=relayed,
            payments_swept=swept,
            jobs_claimed=len(claimed),
            jobs_succeeded=succeeded,
            jobs_retried=retried,
            jobs_dead=dead,
        )

    async def run_forever(
        self,
        *,
        stop_event: asyncio.Event,
        poll_interval_seconds: float = 1.0,
        batch_size: int = 20,
    ) -> None:
        """Poll queue until `stop_event` is set."""
        while not stop_event.is_set():
            try:
                summary = await self.tick_once(batch_size=batch_size)
                if summary.jobs_claimed > 0 or summary.outbox_relayed > 0:
                    continue
            except Exception as exc:
                _LOG.exception("worker_tick_error", error=type(exc).__name__)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop_event.wait(), timeout=poll_interval_seconds)
