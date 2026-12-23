"""Shared factory helpers and standalone runner for FeatureStore and WorkerRuntime."""

from __future__ import annotations

import asyncio
import contextlib
import os
import secrets
import signal
import socket
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import AsyncEngine

from prahari.adapters.crypto import build_key_provider
from prahari.adapters.db.engine import create_db_engine
from prahari.adapters.db.repositories.cases_repo import PostgresCasesRepository
from prahari.adapters.db.repositories.consortium_repo import PostgresConsortiumRepository
from prahari.adapters.db.repositories.holds_repo import PostgresHoldsRepository
from prahari.adapters.db.repositories.partitions_repo import PostgresPartitionMaintainer
from prahari.adapters.db.repositories.retention_repo import PostgresRetentionPurger
from prahari.adapters.db.repositories.trace_repo import PostgresTraceRepository
from prahari.adapters.db.repositories.workers_repo import PostgresJobQueueRepository
from prahari.adapters.db.retention import retention_policy_from_settings
from prahari.adapters.features import (
    InMemoryFeatureStore,
    PostgresFeatureStore,
    RedisFeatureStore,
    ResilientFeatureStore,
)
from prahari.adapters.features.redis_client import create_redis_client
from prahari.adapters.notify.webhook import WebhookSender, parse_webhook_endpoints
from prahari.core.clock import Clock, SystemClock
from prahari.core.crypto import KeyProvider
from prahari.core.logging import configure_logging
from prahari.ports.cases import CasesRepository
from prahari.ports.consortium import ConsortiumRepository
from prahari.ports.feature_store import FeatureStore
from prahari.ports.holds import HoldsRepository
from prahari.ports.trace import TraceRepository
from prahari.ports.workers import JobQueueRepository
from prahari.settings import Settings, get_settings
from prahari.workers.handlers.builtin import WorkerDeps, build_default_handlers
from prahari.workers.runtime import WorkerRuntime

_LOG = structlog.get_logger(__name__)


def unique_worker_id() -> str:
    """Lease owner id that is unique per runtime.

    Job fencing compares this id, so two runtimes must never share one. A bare PID is not
    enough (every container's worker is PID 1), and "worker-1" was shared by the API's
    in-process worker, the tick endpoint and the CLI.
    """
    return f"{socket.gethostname()}-{os.getpid()}-{secrets.token_hex(4)}"


@dataclass(frozen=True, slots=True)
class WorkerRepoOverrides:
    """Optional repository/client overrides for building a WorkerRuntime."""

    worker_id: str = field(default_factory=unique_worker_id)
    key_provider: KeyProvider | None = None
    job_queue_repo: JobQueueRepository | None = None
    cases_repo: CasesRepository | None = None
    holds_repo: HoldsRepository | None = None
    trace_repo: TraceRepository | None = None
    consortium_repo: ConsortiumRepository | None = None
    webhook_sender: WebhookSender | None = None


def build_feature_store(
    settings: Settings,
    *,
    db_engine: AsyncEngine,
    redis_client: Any = None,
) -> FeatureStore:
    """Construct the configured FeatureStore implementation."""
    impl = settings.FEATURE_STORE_IMPL
    if impl == "memory":
        return InMemoryFeatureStore()
    if impl == "postgres":
        return PostgresFeatureStore(db_engine)
    if impl == "redis" and redis_client is None:
        return InMemoryFeatureStore()
    pg = PostgresFeatureStore(db_engine)
    if redis_client is not None:
        # Redis owns only streaming counters; reference signals always come from Postgres,
        # the system of record, so live scoring never runs on unpopulated Redis caches.
        return ResilientFeatureStore(
            primary=RedisFeatureStore(redis_client),
            fallback=pg if impl == "resilient" else None,
            timeout_ms=settings.FEATURE_STORE_TIMEOUT_MS,
            reference=pg,
            reference_timeout_ms=settings.FEATURE_STORE_REFERENCE_TIMEOUT_MS,
        )
    return pg


def build_worker_runtime(
    settings: Settings,
    *,
    worker_engine: AsyncEngine | None,
    clock: Clock,
    feature_store: FeatureStore,
    overrides: WorkerRepoOverrides | None = None,
) -> WorkerRuntime:
    """Construct WorkerRuntime with Postgres repositories and due-hold sweeper."""
    cfg_ovr = overrides or WorkerRepoOverrides()
    kp = cfg_ovr.key_provider or build_key_provider(settings)
    if cfg_ovr.job_queue_repo is not None:
        repo = cfg_ovr.job_queue_repo
    elif worker_engine is not None:
        repo = PostgresJobQueueRepository(worker_engine)
    else:
        msg = "worker_engine is required when job_queue_repo is not supplied"
        raise ValueError(msg)

    keyring = kp.get_pii_keyring()
    resolved_cases = cfg_ovr.cases_repo or (
        PostgresCasesRepository(
            worker_engine,
            cursor_signing_key=kp.get_cursor_signing_key(),
            keyring=keyring,
        )
        if worker_engine is not None
        else None
    )
    resolved_holds = cfg_ovr.holds_repo or (
        PostgresHoldsRepository(
            engine=worker_engine,
            keyring=keyring,
            cursor_signing_key=kp.get_cursor_signing_key(),
        )
        if worker_engine is not None
        else None
    )
    resolved_trace = cfg_ovr.trace_repo or (
        PostgresTraceRepository(
            engine=worker_engine,
            keyring=keyring,
        )
        if worker_engine is not None
        else None
    )
    resolved_consortium = cfg_ovr.consortium_repo or (
        PostgresConsortiumRepository(worker_engine) if worker_engine is not None else None
    )
    resolved_sender = cfg_ovr.webhook_sender or WebhookSender(env=settings.ENV)

    handlers = build_default_handlers(
        WorkerDeps(
            clock=clock,
            feature_store=feature_store,
            cases_repo=resolved_cases,
            holds_repo=resolved_holds,
            trace_repo=resolved_trace,
            consortium_repo=resolved_consortium,
            webhook_sender=resolved_sender,
            webhook_secrets=parse_webhook_endpoints(settings.WEBHOOK_ENDPOINTS_JSON),
        )
    )
    runtime = WorkerRuntime(
        repo=repo,
        clock=clock,
        handlers=handlers,
        worker_id=cfg_ovr.worker_id,
    )

    if resolved_holds is not None:

        async def _sweep_holds(ts: datetime) -> int:
            return await resolved_holds.sweep_due_holds(
                now=ts,
                limit=max(settings.WORKER_BATCH_SIZE, 50),
            )

        runtime.register_sweeper(_sweep_holds)

    if worker_engine is not None and cfg_ovr.job_queue_repo is None:
        purger = PostgresRetentionPurger(
            worker_engine,
            retention_policy_from_settings(settings),
        )
        runtime.register_sweeper(
            throttled_sweeper(purger, interval=timedelta(seconds=settings.RETENTION_PURGE_INTERVAL_SECONDS))
        )
        runtime.register_sweeper(
            throttled_partition_maintenance(
                PostgresPartitionMaintainer(worker_engine), interval=timedelta(hours=6)
            )
        )
    return runtime


def throttled_partition_maintenance(
    maintainer: PostgresPartitionMaintainer, *, interval: timedelta
) -> Callable[[datetime], Awaitable[int]]:
    """Ensure upcoming monthly partitions at most once per ``interval`` (first tick runs it)."""
    last_run: list[datetime] = []

    async def _ensure(ts: datetime) -> int:
        if last_run and ts - last_run[0] < interval:
            return 0
        checked = await maintainer.ensure()
        last_run[:] = [ts]
        return checked

    return _ensure


def throttled_sweeper(
    purger: PostgresRetentionPurger, *, interval: timedelta
) -> Callable[[datetime], Awaitable[int]]:
    """Run the retention purge at most once per ``interval`` (ticks run every second or so)."""
    last_run: list[datetime] = []

    async def _purge(ts: datetime) -> int:
        if last_run and ts - last_run[0] < interval:
            return 0
        result = await purger.purge(now=ts)
        last_run[:] = [ts]
        if result.total:
            _LOG.info(
                "retention_purged",
                jobs=result.jobs,
                outbox=result.outbox,
                idempotency_keys=result.idempotency_keys,
                request_nonces=result.request_nonces,
                revoked_tokens=result.revoked_tokens,
            )
        return result.total

    return _purge


async def run_standalone_worker() -> None:
    """Run the standalone Postgres/Redis worker loop until SIGINT/SIGTERM."""
    cfg = get_settings()
    configure_logging(cfg.LOG_LEVEL)
    worker_engine = create_db_engine(cfg, worker=True)
    redis_client = create_redis_client(cfg) if cfg.REDIS_URL is not None else None
    clock = SystemClock()
    feature_store = build_feature_store(cfg, db_engine=worker_engine, redis_client=redis_client)
    worker_id = unique_worker_id()
    runtime = build_worker_runtime(
        cfg,
        worker_engine=worker_engine,
        clock=clock,
        feature_store=feature_store,
        overrides=WorkerRepoOverrides(worker_id=worker_id),
    )

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, stop_event.set)

    _LOG.info(
        "standalone_worker_started",
        worker_id=worker_id,
        poll_interval_ms=cfg.WORKER_POLL_INTERVAL_MS,
        batch_size=cfg.WORKER_BATCH_SIZE,
    )
    try:
        await runtime.run_forever(
            stop_event=stop_event,
            poll_interval_seconds=cfg.WORKER_POLL_INTERVAL_MS / 1000.0,
            batch_size=cfg.WORKER_BATCH_SIZE,
        )
    finally:
        if redis_client is not None:
            await redis_client.aclose()
        await worker_engine.dispose()
        _LOG.info("standalone_worker_stopped", worker_id=worker_id)
