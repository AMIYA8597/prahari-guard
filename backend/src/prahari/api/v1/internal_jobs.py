"""Internal scheduler tick endpoint signed with TICK_SECRET HMAC-SHA256."""

from __future__ import annotations

import hmac
from datetime import datetime

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict

from prahari.adapters.db.engine import create_db_engine
from prahari.adapters.db.repositories.cases_repo import PostgresCasesRepository
from prahari.adapters.db.repositories.consortium_repo import PostgresConsortiumRepository
from prahari.adapters.db.repositories.holds_repo import PostgresHoldsRepository
from prahari.adapters.db.repositories.trace_repo import PostgresTraceRepository
from prahari.adapters.db.repositories.workers_repo import PostgresJobQueueRepository
from prahari.adapters.notify.webhook import WebhookSender
from prahari.api.security import get_clock
from prahari.api.v1.deps_b6 import get_feature_store
from prahari.core.crypto import AesGcmKeyring, constant_time_eq
from prahari.core.errors import UnauthenticatedError
from prahari.ports.consortium import ConsortiumRepository
from prahari.ports.holds import HoldsRepository
from prahari.ports.trace import TraceRepository
from prahari.ports.workers import JobQueueRepository
from prahari.settings import Settings
from prahari.workers.handlers.builtin import WorkerDeps, build_default_handlers
from prahari.workers.runner import WorkerRuntime

router = APIRouter(prefix="/internal/jobs", tags=["internal"])

_MAX_TICK_SKEW_SECONDS = 300


class TickSummaryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reclaimed_leases: int
    outbox_relayed: int
    payments_swept: int
    jobs_claimed: int
    jobs_succeeded: int
    jobs_retried: int
    jobs_dead: int


def verify_tick_signature(
    *, settings: Settings, ts_header: str | None, sig_header: str | None, now_ts: float
) -> None:
    """Validate `X-Tick-Timestamp` and `X-Tick-Signature` matching pg_cron & ticker workflow."""
    if not ts_header or not sig_header:
        msg = "Missing X-Tick-Timestamp or X-Tick-Signature header"
        raise UnauthenticatedError(msg)
    try:
        ts_val = int(ts_header.strip())
    except ValueError as exc:
        msg = "Invalid X-Tick-Timestamp header"
        raise UnauthenticatedError(msg) from exc

    if abs(now_ts - ts_val) > _MAX_TICK_SKEW_SECONDS:
        msg = "Tick timestamp outside permitted skew window"
        raise UnauthenticatedError(msg)

    msg_bytes = str(ts_val).encode("utf-8")
    raw_secret_sig = hmac.new(
        settings.TICK_SECRET.get_secret_value().encode("utf-8"),
        msg_bytes,
        "sha256",
    ).hexdigest()
    decoded_secret_sig = hmac.new(settings.tick_secret_bytes, msg_bytes, "sha256").hexdigest()
    provided = sig_header.strip().lower()
    if not (constant_time_eq(provided, raw_secret_sig) or constant_time_eq(provided, decoded_secret_sig)):
        msg = "Invalid tick HMAC signature"
        raise UnauthenticatedError(msg)


def get_worker_runtime(request: Request) -> WorkerRuntime:
    """Resolve WorkerRuntime from app.state or construct one over worker engine."""
    runtime: WorkerRuntime | None = getattr(request.app.state, "worker_runtime", None)
    if runtime is not None:
        return runtime

    settings: Settings = request.app.state.settings
    clock = get_clock(request)
    worker_engine = getattr(request.app.state, "worker_db_engine", None)
    repo: JobQueueRepository | None = getattr(request.app.state, "job_queue_repo", None)
    if repo is None:
        if worker_engine is None:
            worker_engine = create_db_engine(settings, worker=True)
            request.app.state.worker_db_engine = worker_engine
        repo = PostgresJobQueueRepository(worker_engine)
        request.app.state.job_queue_repo = repo

    feature_store = getattr(request.app.state, "feature_store", None)
    if feature_store is None:
        feature_store = get_feature_store(request)
    cases_repo = getattr(request.app.state, "cases_repo", None)
    if cases_repo is None and worker_engine is not None:
        cases_repo = PostgresCasesRepository(
            worker_engine,
            cursor_signing_key=settings.cursor_signing_key_bytes,
        )
    holds_repo: HoldsRepository | None = getattr(request.app.state, "holds_repo", None)
    if holds_repo is None and worker_engine is not None:
        holds_repo = PostgresHoldsRepository(
            engine=worker_engine,
            keyring=AesGcmKeyring(settings.pii_keys, settings.PII_ACTIVE_KID),
            cursor_signing_key=settings.cursor_signing_key_bytes,
        )
    trace_repo: TraceRepository | None = getattr(request.app.state, "trace_repo", None)
    if trace_repo is None and worker_engine is not None:
        trace_repo = PostgresTraceRepository(
            engine=worker_engine,
            keyring=AesGcmKeyring(settings.pii_keys, settings.PII_ACTIVE_KID),
        )
    consortium_repo: ConsortiumRepository | None = getattr(request.app.state, "consortium_repo", None)
    if consortium_repo is None and worker_engine is not None:
        consortium_repo = PostgresConsortiumRepository(worker_engine)
    sender = WebhookSender(env=settings.ENV)
    handlers = build_default_handlers(
        WorkerDeps(
            clock=clock,
            feature_store=feature_store,
            cases_repo=cases_repo,
            holds_repo=holds_repo,
            trace_repo=trace_repo,
            consortium_repo=consortium_repo,
            webhook_sender=sender,
        )
    )
    runtime = WorkerRuntime(repo=repo, clock=clock, handlers=handlers)
    if holds_repo is not None:

        async def _sweep_holds(ts: datetime) -> int:
            return await holds_repo.sweep_due_holds(now=ts, limit=max(settings.WORKER_BATCH_SIZE, 50))

        runtime.register_sweeper(_sweep_holds)
    request.app.state.worker_runtime = runtime
    return runtime


@router.post("/tick", response_model=TickSummaryResponse)
async def trigger_tick(request: Request) -> TickSummaryResponse:
    """Authenticate internal pg_net/GitHub ticker ping and run one worker/sweeper cycle."""
    settings: Settings = request.app.state.settings
    clock = get_clock(request)
    verify_tick_signature(
        settings=settings,
        ts_header=request.headers.get("X-Tick-Timestamp"),
        sig_header=request.headers.get("X-Tick-Signature"),
        now_ts=clock.now().timestamp(),
    )
    runtime = get_worker_runtime(request)
    summary = await runtime.tick_once(batch_size=settings.WORKER_BATCH_SIZE)
    return TickSummaryResponse(
        reclaimed_leases=summary.reclaimed_leases,
        outbox_relayed=summary.outbox_relayed,
        payments_swept=summary.payments_swept,
        jobs_claimed=summary.jobs_claimed,
        jobs_succeeded=summary.jobs_succeeded,
        jobs_retried=summary.jobs_retried,
        jobs_dead=summary.jobs_dead,
    )
