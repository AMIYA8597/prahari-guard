"""FastAPI application factory and lifecycle management."""

from __future__ import annotations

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
from redis.asyncio import Redis

from prahari import __version__
from prahari.adapters.db.engine import create_db_engine
from prahari.api.errors import register_exception_handlers
from prahari.api.middleware.body_limit import BodyLimitMiddleware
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
from prahari.api.v1.dev_scenarios import router as dev_scenarios_router
from prahari.api.v1.health import router as health_router
from prahari.api.v1.holds import router as holds_router
from prahari.api.v1.ingest import router as ingest_router
from prahari.api.v1.internal_jobs import router as internal_jobs_router
from prahari.api.v1.investigator import router as investigator_router
from prahari.api.v1.payments import router as payments_router
from prahari.api.v1.trace import router as trace_router
from prahari.core.logging import configure_logging
from prahari.settings import Settings, get_settings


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
        if getattr(app_instance.state, "db_engine", None) is None:
            app_instance.state.db_engine = create_db_engine(cfg)
        if cfg.REDIS_URL is not None and getattr(app_instance.state, "redis", None) is None:
            app_instance.state.redis = Redis.from_url(
                cfg.REDIS_URL.get_secret_value(),
                decode_responses=False,
            )
        try:
            yield
        finally:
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
    app.add_middleware(SecurityHeadersMiddleware, enable_hsts=(cfg.ENV != "dev"))
    app.add_middleware(
        BodyLimitMiddleware,
        default_max_bytes=cfg.MAX_BODY_BYTES,
        batch_max_bytes=cfg.MAX_BATCH_BODY_BYTES,
    )
    app.add_middleware(TimingMiddleware)
    app.add_middleware(RequestIdMiddleware)

    register_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(admin_auth_router)
    app.include_router(ingest_router)
    app.include_router(admin_risk_feeds_router)
    app.include_router(payments_router)
    app.include_router(customers_router)
    app.include_router(admin_policies_router)
    app.include_router(admin_models_router)
    app.include_router(cases_router)
    app.include_router(holds_router)
    app.include_router(trace_router)
    app.include_router(consortium_router)
    app.include_router(investigator_router)
    app.include_router(internal_jobs_router)
    if cfg.ENV in ("dev", "demo"):
        app.include_router(dev_scenarios_router)
    _configure_otel(app, cfg)
    return app
