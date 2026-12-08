"""API tests for health, version, metrics, middleware, and T-CORE-05 problem+json errors."""

from __future__ import annotations

import asyncio
import contextlib
import json
from http import HTTPStatus
from io import StringIO
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import APIRouter
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel, SecretStr

from prahari.core import errors
from prahari.core.logging import get_logger
from prahari.main import create_app
from tests.conftest import make_test_settings

pytestmark = pytest.mark.api


class _SamplePayload(BaseModel):
    amount_paise: int


@pytest.mark.parametrize(
    "exc_cls",
    [
        errors.ValidationError,
        errors.UnauthenticatedError,
        errors.ForbiddenError,
        errors.NotFoundError,
        errors.ConflictError,
        errors.IdempotencyConflictError,
        errors.IdempotencyInProgressError,
        errors.InvalidStateTransitionError,
        errors.SopViolationError,
        errors.UnknownEvidenceError,
        errors.PolicyInvalidError,
        errors.PayloadTooLargeError,
        errors.RateLimitedError,
        errors.DependencyUnavailableError,
        errors.InternalServerError,
    ],
)
async def test_t_core_05_problem_json_for_all_error_classes(exc_cls: type[errors.PrahariError]) -> None:
    """T-CORE-05: every PrahariError subclass renders RFC 9457 application/problem+json."""
    app = create_app(make_test_settings())
    probe = APIRouter()

    @probe.get("/_test/raise")
    async def _raise_err() -> None:
        raise exc_cls("custom detail")

    app.include_router(probe)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/_test/raise", headers={"X-Request-Id": "req-probe-1"})

    assert resp.status_code == int(exc_cls.http_status)
    assert resp.headers["content-type"].startswith("application/problem+json")
    assert resp.headers["x-request-id"] == "req-probe-1"
    body = resp.json()
    assert body == {
        "type": f"urn:prahari:problem:{exc_cls.code}",
        "title": exc_cls.title,
        "status": int(exc_cls.http_status),
        "detail": "custom detail",
        "instance": "req-probe-1",
    }


async def test_validation_and_unhandled_error_problem_json() -> None:
    app = create_app(make_test_settings())
    probe = APIRouter()

    @probe.post("/_test/validate")
    async def _validate(payload: _SamplePayload) -> dict[str, int]:
        return {"amount": payload.amount_paise}

    @probe.get("/_test/boom")
    async def _boom() -> None:
        raise RuntimeError("secret stack trace details")

    app.include_router(probe)

    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False),
        base_url="http://test",
    ) as client:
        val_resp = await client.post("/_test/validate", json={"amount_paise": "not-int"})
        boom_resp = await client.get("/_test/boom")

    assert val_resp.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert val_resp.headers["content-type"].startswith("application/problem+json")
    assert val_resp.json()["type"] == "urn:prahari:problem:validation_error"
    assert len(val_resp.json()["errors"]) >= 1

    assert boom_resp.status_code == HTTPStatus.INTERNAL_SERVER_ERROR
    assert boom_resp.headers["content-type"].startswith("application/problem+json")
    assert "secret stack trace details" not in boom_resp.text


async def test_health_live_version_and_security_headers() -> None:
    app = create_app(make_test_settings())
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        live = await client.get("/health/live")
        ver = await client.get("/version")

    assert live.status_code == HTTPStatus.OK
    assert live.json() == {"status": "ok"}
    assert live.headers["x-content-type-options"] == "nosniff"
    assert live.headers["referrer-policy"] == "no-referrer"
    assert live.headers["x-frame-options"] == "DENY"
    assert live.headers["cache-control"] == "no-store"
    assert "x-request-id" in live.headers

    assert ver.status_code == HTTPStatus.OK
    assert ver.json()["name"] == "prahari"
    assert ver.json()["env"] == "test"


async def test_metrics_bearer_auth() -> None:
    settings = make_test_settings()
    app = create_app(settings)
    token = settings.METRICS_TOKEN.get_secret_value()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        unauth = await client.get("/metrics")
        bad = await client.get("/metrics", headers={"Authorization": "Bearer wrong"})
        ok = await client.get("/metrics", headers={"Authorization": f"Bearer {token}"})

    assert unauth.status_code == HTTPStatus.UNAUTHORIZED
    assert bad.status_code == HTTPStatus.UNAUTHORIZED
    assert ok.status_code == HTTPStatus.OK
    assert "prahari_http_requests_total" in ok.text


async def test_health_ready_up_and_broken_db() -> None:
    broken_settings = make_test_settings(
        DATABASE_URL=SecretStr(
            "postgresql+asyncpg://bad:bad@127.0.0.1:59999/nonexistent"  # pragma: allowlist secret
        ),
    )
    app_broken = create_app(broken_settings)
    async with AsyncClient(transport=ASGITransport(app=app_broken), base_url="http://test") as client:
        resp_down = await client.get("/health/ready")
    assert resp_down.status_code == HTTPStatus.SERVICE_UNAVAILABLE
    assert resp_down.json()["type"] == "urn:prahari:problem:dependency_unavailable"

    # Mocked healthy DB engine
    app_ok = create_app(make_test_settings())
    mock_result = MagicMock()
    mock_result.one.return_value = (1, True)
    mock_conn = AsyncMock()
    mock_conn.execute.return_value = mock_result
    mock_cm = AsyncMock()
    mock_cm.__aenter__.return_value = mock_conn
    mock_cm.__aexit__.return_value = False
    mock_engine = MagicMock()
    mock_engine.connect.return_value = mock_cm
    app_ok.state.db_engine = mock_engine

    async with AsyncClient(transport=ASGITransport(app=app_ok), base_url="http://test") as client:
        resp_up = await client.get("/health/ready")
    assert resp_up.status_code == HTTPStatus.OK
    assert resp_up.json() == {"status": "ready", "components": {"db": "ok", "redis": "skipped"}}

    # Mocked Redis ok + Redis down
    app_redis = create_app(make_test_settings(REDIS_URL=SecretStr("redis://127.0.0.1:6379/0")))
    app_redis.state.db_engine = mock_engine
    mock_redis = AsyncMock()
    mock_redis.ping.return_value = True
    app_redis.state.redis = mock_redis
    async with AsyncClient(transport=ASGITransport(app=app_redis), base_url="http://test") as client:
        resp_redis_ok = await client.get("/health/ready")
    assert resp_redis_ok.status_code == HTTPStatus.OK
    assert resp_redis_ok.json()["components"]["redis"] == "ok"

    mock_redis.ping.return_value = False
    async with AsyncClient(transport=ASGITransport(app=app_redis), base_url="http://test") as client:
        resp_redis_down = await client.get("/health/ready")
    assert resp_redis_down.status_code == HTTPStatus.SERVICE_UNAVAILABLE


async def test_health_ready_clamd_check() -> None:
    """Configured ClamAV clamd fails closed when unreachable and succeeds when zPING returns PONG."""
    mock_result = MagicMock()
    mock_result.one.return_value = (1, True)
    mock_conn = AsyncMock()
    mock_conn.execute.return_value = mock_result
    mock_cm = AsyncMock()
    mock_cm.__aenter__.return_value = mock_conn
    mock_cm.__aexit__.return_value = False
    mock_engine = MagicMock()
    mock_engine.connect.return_value = mock_cm

    async def _handle_ping(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            cmd = await reader.readuntil(b"\x00")
            if cmd == b"zPING\x00":
                writer.write(b"PONG\x00")
            await writer.drain()
        finally:
            writer.close()
            with contextlib.suppress(OSError):
                await writer.wait_closed()

    clam_srv = await asyncio.start_server(_handle_ping, "127.0.0.1", 0)
    clam_port = int(clam_srv.sockets[0].getsockname()[1])
    try:
        app_clam = create_app(make_test_settings(CLAMD_HOST="127.0.0.1", CLAMD_PORT=clam_port))
        app_clam.state.db_engine = mock_engine
        async with AsyncClient(transport=ASGITransport(app=app_clam), base_url="http://test") as client:
            resp_clam_ok = await client.get("/health/ready")
        assert resp_clam_ok.status_code == HTTPStatus.OK
        assert resp_clam_ok.json()["components"]["clamd"] == "ok"
    finally:
        clam_srv.close()
        await clam_srv.wait_closed()

    app_clam_down = create_app(make_test_settings(CLAMD_HOST="127.0.0.1", CLAMD_PORT=clam_port))
    app_clam_down.state.db_engine = mock_engine
    async with AsyncClient(transport=ASGITransport(app=app_clam_down), base_url="http://test") as client:
        resp_clam_down = await client.get("/health/ready")
    assert resp_clam_down.status_code == HTTPStatus.SERVICE_UNAVAILABLE


async def test_health_ready_blank_clamd_host_is_not_configured() -> None:
    """Compose passes `CLAMD_HOST=""` when unset; readiness must skip clamd, not fail closed."""
    mock_result = MagicMock()
    mock_result.one.return_value = (1, True)
    mock_conn = AsyncMock()
    mock_conn.execute.return_value = mock_result
    mock_cm = AsyncMock()
    mock_cm.__aenter__.return_value = mock_conn
    mock_cm.__aexit__.return_value = False
    mock_engine = MagicMock()
    mock_engine.connect.return_value = mock_cm

    app_blank = create_app(make_test_settings(CLAMD_HOST="", CLAMD_SOCKET="  "))
    app_blank.state.db_engine = mock_engine
    async with AsyncClient(transport=ASGITransport(app=app_blank), base_url="http://test") as client:
        resp = await client.get("/health/ready")
    assert resp.status_code == HTTPStatus.OK
    assert "clamd" not in resp.json()["components"]


async def test_body_size_limit_middleware() -> None:
    app = create_app(make_test_settings(MAX_BODY_BYTES=1024))
    probe = APIRouter()

    @probe.post("/_test/echo")
    async def _echo() -> dict[str, str]:
        return {"ok": "yes"}

    app.include_router(probe)
    oversized = json.dumps({"pad": "x" * 2048})
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.post(
            "/_test/echo",
            content=oversized,
            headers={"Content-Type": "application/json"},
        )
    assert resp.status_code == HTTPStatus.REQUEST_ENTITY_TOO_LARGE
    assert resp.json()["type"] == "urn:prahari:problem:payload_too_large"


async def test_request_log_redacts_mobile_number() -> None:
    """Handling a request containing '+91 98765 43210' emits redacted JSON logs."""
    buf = StringIO()
    with patch("sys.stdout", buf):
        app = create_app(make_test_settings())
        probe = APIRouter()

        @probe.post("/_test/log-mobile")
        async def _log_mobile(payload: dict[str, str]) -> dict[str, str]:
            get_logger("api.probe").info("received_contact", mobile=payload["mobile"])
            return {"status": "ok"}

        app.include_router(probe)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.post("/_test/log-mobile", json={"mobile": "+91 98765 43210"})

    assert resp.status_code == HTTPStatus.OK
    logged = buf.getvalue()
    assert "98765" not in logged
    assert "[REDACTED]" in logged
