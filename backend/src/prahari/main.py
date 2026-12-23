"""FastAPI application factory and lifecycle management."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from prahari import __version__
from prahari.adapters.crypto import build_key_provider
from prahari.adapters.db.engine import create_db_engine
from prahari.adapters.features.redis_client import create_redis_client
from prahari.api.errors import register_exception_handlers
from prahari.api.middleware.body_limit import BodyLimitMiddleware
from prahari.api.middleware.proxy_tls import TrustedProxyAndHttpsMiddleware
from prahari.api.middleware.request_id import RequestIdMiddleware
from prahari.api.middleware.security_headers import SecurityHeadersMiddleware
from prahari.api.middleware.timing import TimingMiddleware
from prahari.api.v1.admin_auth import router as admin_auth_router
from prahari.api.v1.admin_models import router as admin_models_router
from prahari.api.v1.admin_policies import router as admin_policies_router
from prahari.api.v1.admin_risk_feeds import router as admin_risk_feeds_router
from prahari.api.v1.cases import router as cases_router
from prahari.api.v1.consortium import router as consortium_router
from prahari.api.v1.customers import router as customers_router
from prahari.api.v1.deps_b6 import build_payer_model
from prahari.api.v1.dev_scenarios import router as dev_scenarios_router
from prahari.api.v1.evidence import router as evidence_router
from prahari.api.v1.health import router as health_router
from prahari.api.v1.holds import router as holds_router
from prahari.api.v1.ingest import router as ingest_router
from prahari.api.v1.internal_jobs import router as internal_jobs_router
from prahari.api.v1.investigator import router as investigator_router
from prahari.api.v1.payments import router as payments_router
from prahari.api.v1.trace import router as trace_router
from prahari.core.clock import SystemClock
from prahari.core.logging import configure_logging
from prahari.settings import Settings, get_settings
from prahari.workers.bootstrap import WorkerRepoOverrides, build_feature_store, build_worker_runtime
from prahari.workers.runner import WorkerRuntime


def _start_inprocess_worker(
    app_instance: FastAPI,
    cfg: Settings,
) -> tuple[asyncio.Event, asyncio.Task[None]] | None:
    if not cfg.RUN_INPROCESS_WORKER:
        return None
    stop_event = asyncio.Event()
    runtime: WorkerRuntime | None = getattr(app_instance.state, "worker_runtime", None)
    if runtime is None:
        worker_engine = getattr(app_instance.state, "worker_db_engine", None)
        if worker_engine is None:
            worker_engine = create_db_engine(cfg, worker=True)
            app_instance.state.worker_db_engine = worker_engine
        clock = getattr(app_instance.state, "clock", None) or SystemClock()
        feature_store = getattr(app_instance.state, "feature_store", None)
        if feature_store is None:
            feature_store = build_feature_store(
                cfg,
                db_engine=app_instance.state.db_engine,
                redis_client=getattr(app_instance.state, "redis", None),
            )
            app_instance.state.feature_store = feature_store
        runtime = build_worker_runtime(
            cfg,
            worker_engine=worker_engine,
            clock=clock,
            feature_store=feature_store,
            overrides=WorkerRepoOverrides(key_provider=app_instance.state.key_provider),
        )
        app_instance.state.worker_runtime = runtime
    task = asyncio.create_task(
        runtime.run_forever(
            stop_event=stop_event,
            poll_interval_seconds=cfg.WORKER_POLL_INTERVAL_MS / 1000.0,
            batch_size=cfg.WORKER_BATCH_SIZE,
        ),
        name="prahari-inprocess-worker",
    )
    app_instance.state.inprocess_worker_task = task
    return stop_event, task


async def _stop_inprocess_worker(handle: tuple[asyncio.Event, asyncio.Task[None]] | None) -> None:
    if handle is None:
        return
    stop_event, task = handle
    stop_event.set()
    try:
        await asyncio.wait_for(task, timeout=5.0)
    except TimeoutError:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


def _register_routers(app: FastAPI, cfg: Settings) -> None:
    for router in (
        health_router,
        admin_auth_router,
        ingest_router,
        admin_risk_feeds_router,
        payments_router,
        customers_router,
        admin_policies_router,
        admin_models_router,
        cases_router,
        evidence_router,
        holds_router,
        trace_router,
        consortium_router,
        investigator_router,
        internal_jobs_router,
    ):
        app.include_router(router)
    if cfg.ENV in ("dev", "demo"):
        app.include_router(dev_scenarios_router)


def _configure_otel(app: FastAPI, settings: Settings) -> None:
    if not settings.OTEL_EXPORTER_OTLP_ENDPOINT:
        return
    resource = Resource.create({"service.name": "prahari", "service.version": __version__})
    provider = TracerProvider(resource=resource)
    exporter = OTLPSpanExporter(endpoint=settings.OTEL_EXPORTER_OTLP_ENDPOINT)
    provider.add_span_processor(BatchSpanProcessor(exporter))
    trace.set_tracer_provider(provider)
    FastAPIInstrumentor.instrument_app(app, tracer_provider=provider)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the PRAHARI FastAPI application."""
    cfg = settings or get_settings()
    configure_logging(cfg.LOG_LEVEL)

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI) -> AsyncIterator[None]:
        if getattr(app_instance.state, "key_provider", None) is None:
            app_instance.state.key_provider = build_key_provider(cfg)
        if getattr(app_instance.state, "db_engine", None) is None:
            app_instance.state.db_engine = create_db_engine(cfg)
        if cfg.REDIS_URL is not None and getattr(app_instance.state, "redis", None) is None:
            app_instance.state.redis = create_redis_client(cfg)
        if cfg.PAYER_MODEL_PROVIDER == "onnx" and getattr(app_instance.state, "payer_model", None) is None:
            # Load (and checksum-verify) the ONNX model before serving: a bad model in prod
            # fails startup instead of the first scoring request. Off the loop: it is file I/O.
            app_instance.state.payer_model = await asyncio.to_thread(build_payer_model, cfg)
        worker_handle = _start_inprocess_worker(app_instance, cfg)
        try:
            yield
        finally:
            await _stop_inprocess_worker(worker_handle)
            redis_client = getattr(app_instance.state, "redis", None)
            if redis_client is not None:
                await redis_client.aclose()
            db_engine = getattr(app_instance.state, "db_engine", None)
            if db_engine is not None:
                await db_engine.dispose()
            worker_engine = getattr(app_instance.state, "worker_db_engine", None)
            if worker_engine is not None:
                await worker_engine.dispose()

    app = FastAPI(
        title="PRAHARI",
        version=__version__,
        description=(
            "Real-time APP scam interception, mule detection, golden-hour trace, and RBI SOP debit-hold API."
        ),
        lifespan=lifespan,
    )
    app.state.settings = cfg

    # Middleware order: outer -> inner (last added runs first on request)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "X-Request-Id",
            "Idempotency-Key",
            "X-Prahari-Tenant",
        ],
    )
    app.add_middleware(
        BodyLimitMiddleware,
        default_max_bytes=cfg.MAX_BODY_BYTES,
        batch_max_bytes=cfg.MAX_BATCH_BODY_BYTES,
    )
    app.add_middleware(
        TrustedProxyAndHttpsMiddleware,
        enforce_https=cfg.enforce_https,
        trusted_networks=cfg.trusted_proxy_networks,
    )
    app.add_middleware(SecurityHeadersMiddleware, enable_hsts=(cfg.ENV == "prod"))
    app.add_middleware(TimingMiddleware)
    app.add_middleware(RequestIdMiddleware)

    register_exception_handlers(app)
    _register_routers(app, cfg)
    _configure_otel(app, cfg)
    return app
