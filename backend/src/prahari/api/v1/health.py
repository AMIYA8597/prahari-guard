"""Health, readiness, version, and Prometheus metrics endpoints."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from prahari import __version__
from prahari.adapters.db.engine import create_db_engine
from prahari.adapters.storage.local_evidence import FailClosedMalwareScanner
from prahari.core.crypto import constant_time_eq
from prahari.core.errors import DependencyUnavailableError, UnauthenticatedError
from prahari.settings import Settings

router = APIRouter(tags=["system"])


def _get_engine(request: Request) -> AsyncEngine:
    engine: AsyncEngine | None = getattr(request.app.state, "db_engine", None)
    if engine is None:
        settings: Settings = request.app.state.settings
        engine = create_db_engine(settings)
        request.app.state.db_engine = engine
    return engine


@router.get("/health/live")
async def health_live() -> dict[str, str]:
    """Liveness probe (process alive)."""
    return {"status": "ok"}


@router.get("/health/ready")
async def health_ready(request: Request) -> dict[str, Any]:
    """Readiness probe checking DB connectivity under prahari_api and optional Redis."""
    settings: Settings = request.app.state.settings
    engine = _get_engine(request)

    try:
        async with asyncio.timeout(3.0), engine.connect() as conn:
            res = await conn.execute(
                text("select 1, (to_regclass('prahari.tenants') is not null)"),
            )
            row = res.one()
    except Exception as exc:
        msg = f"Database readiness check failed: {type(exc).__name__}"
        raise DependencyUnavailableError(msg) from exc

    if not bool(row[1]):
        msg = "Schema prahari migrations not applied"
        raise DependencyUnavailableError(msg)

    redis_status = "skipped"
    redis_client = getattr(request.app.state, "redis", None)
    if settings.REDIS_URL is not None and redis_client is not None:
        try:
            async with asyncio.timeout(2.0):
                pong = await redis_client.ping()
        except Exception as exc:
            msg = f"Redis readiness check failed: {type(exc).__name__}"
            raise DependencyUnavailableError(msg) from exc
        if not pong:
            msg = "Redis PING returned false"
            raise DependencyUnavailableError(msg)
        redis_status = "ok"

    components: dict[str, str] = {
        "db": "ok",
        "redis": redis_status,
    }
    scanner = FailClosedMalwareScanner(
        clamd_host=settings.CLAMD_HOST,
        clamd_port=settings.CLAMD_PORT,
        clamd_socket=settings.CLAMD_SOCKET,
        timeout_seconds=min(settings.EVIDENCE_SCAN_TIMEOUT_SECONDS, 2.0),
    )
    # Blank values (e.g. compose `CLAMD_HOST: ${CLAMD_HOST:-}`) mean "not configured".
    if scanner.clamd_configured:
        if not await scanner.ping():
            msg = "ClamAV clamd readiness check failed"
            raise DependencyUnavailableError(msg)
        components["clamd"] = "ok"

    return {
        "status": "ready",
        "components": components,
    }


@router.get("/version")
async def version(request: Request) -> dict[str, str]:
    """Return service name, version, and active environment."""
    settings: Settings = request.app.state.settings
    return {
        "name": "prahari",
        "version": __version__,
        "env": settings.ENV,
    }


@router.get("/metrics")
async def metrics(request: Request) -> Response:
    """Expose Prometheus metrics protected by METRICS_TOKEN bearer token."""
    settings: Settings = request.app.state.settings
    auth_header = request.headers.get("Authorization", "")
    prefix = "Bearer "
    if not auth_header.startswith(prefix):
        msg = "Missing metrics bearer token"
        raise UnauthenticatedError(msg)
    provided = auth_header[len(prefix) :]
    expected = settings.METRICS_TOKEN.get_secret_value()
    if not constant_time_eq(provided, expected):
        msg = "Invalid metrics bearer token"
        raise UnauthenticatedError(msg)
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)
