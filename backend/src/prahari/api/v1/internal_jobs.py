"""Internal scheduler tick endpoint signed with TICK_SECRET HMAC-SHA256."""

from __future__ import annotations

import hmac
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict

from prahari.adapters.db.engine import create_db_engine
from prahari.adapters.db.repositories.workers_repo import PostgresJobQueueRepository
from prahari.api.security import get_clock, get_key_provider, get_nonce_store
from prahari.api.v1.deps_b6 import get_feature_store
from prahari.core.crypto import constant_time_eq
from prahari.core.errors import UnauthenticatedError
from prahari.ports.workers import JobQueueRepository
from prahari.settings import Settings
from prahari.workers.bootstrap import WorkerRepoOverrides, build_worker_runtime
from prahari.workers.runner import WorkerRuntime

router = APIRouter(prefix="/internal/jobs", tags=["internal"])

_MAX_TICK_SKEW_SECONDS = 300
_TICK_NONCE_CLIENT_ID = UUID("00000000-0000-0000-0000-000000000001")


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
    *,
    settings: Settings,
    ts_header: str | None,
    sig_header: str | None,
    now_ts: float,
    tick_secret_bytes: bytes | None = None,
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
    provided = sig_header.strip().lower()
    decoded_key = tick_secret_bytes or settings.tick_secret_bytes
    decoded_secret_sig = hmac.new(decoded_key, msg_bytes, "sha256").hexdigest()
    matched = constant_time_eq(provided, decoded_secret_sig)
    if settings.TICK_SECRET is not None:
        raw_secret_sig = hmac.new(
            settings.TICK_SECRET.get_secret_value().encode("utf-8"),
            msg_bytes,
            "sha256",
        ).hexdigest()
        matched = matched or constant_time_eq(provided, raw_secret_sig)
    if not matched:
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
    runtime = build_worker_runtime(
        settings,
        worker_engine=worker_engine,
        clock=clock,
        feature_store=feature_store,
        overrides=WorkerRepoOverrides(
            key_provider=get_key_provider(request),
            job_queue_repo=repo,
            cases_repo=getattr(request.app.state, "worker_cases_repo", None)
            or getattr(request.app.state, "cases_repo", None),
            holds_repo=getattr(request.app.state, "worker_holds_repo", None)
            or getattr(request.app.state, "holds_repo", None),
            trace_repo=getattr(request.app.state, "worker_trace_repo", None)
            or getattr(request.app.state, "trace_repo", None),
            consortium_repo=getattr(request.app.state, "worker_consortium_repo", None)
            or getattr(request.app.state, "consortium_repo", None),
        ),
    )
    request.app.state.worker_runtime = runtime
    return runtime


@router.post("/tick", response_model=TickSummaryResponse)
async def trigger_tick(request: Request) -> TickSummaryResponse:
    """Authenticate internal pg_net/GitHub ticker ping and run one worker/sweeper cycle."""
    settings: Settings = request.app.state.settings
    clock = get_clock(request)
    now = clock.now()
    ts_header = request.headers.get("X-Tick-Timestamp")
    sig_header = request.headers.get("X-Tick-Signature")
    verify_tick_signature(
        settings=settings,
        ts_header=ts_header,
        sig_header=sig_header,
        now_ts=now.timestamp(),
        tick_secret_bytes=get_key_provider(request).get_tick_secret(),
    )
    nonce_key = f"tick:{int(ts_header.strip())}:{(sig_header or '').strip().lower()[:32]}"  # type: ignore[union-attr]
    nonce_store = get_nonce_store(request)
    if not await nonce_store.check_and_record(
        _TICK_NONCE_CLIENT_ID,
        nonce_key,
        now,
        _MAX_TICK_SKEW_SECONDS * 2,
    ):
        msg = "Replayed tick signature"
        raise UnauthenticatedError(msg)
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
