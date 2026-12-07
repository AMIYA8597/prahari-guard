"""API & CLI tests for dev scenarios, ENV=prod unmounting, and replay CLI (Phase B13)."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import httpx
import jwt as pyjwt
from pydantic import SecretStr
from typer.testing import CliRunner

from prahari.adapters.auth.rate_limit import InMemoryGcraRateLimiter
from prahari.api.security import JwksVerifier
from prahari.application.retention import run_archive_dry_run
from prahari.cli.app import app as cli_app
from prahari.core.clock import MutableClock
from prahari.domain.enums import Role, TenantKind
from prahari.main import create_app
from tests.conftest import make_test_settings
from tests.factories.auth_fakes import FakeAuthRepository, FakeIdempotencyStore, FakeNonceStore

_HS_SECRET = "b13-test-hs256-secret-32-bytes-minimum!"  # noqa: S105  # pragma: allowlist secret


def _tok(uid: UUID, settings: Any, clock: MutableClock) -> str:
    return str(
        pyjwt.encode(
            {
                "sub": str(uid),
                "aud": settings.SUPABASE_JWT_AUDIENCE,
                "iss": settings.effective_jwt_issuer,
                "iat": int(clock.now().timestamp()) - 10,
                "nbf": int(clock.now().timestamp()) - 10,
                "exp": int(clock.now().timestamp()) + 36000,
            },
            _HS_SECRET,
            algorithm="HS256",
        )
    )


async def test_dev_scenarios_route_and_prod_unmount() -> None:
    """Dev scenarios work for BANK_ADMIN in demo env and are not mounted in prod."""
    now = datetime(2026, 12, 4, 20, 0, tzinfo=UTC)
    clock = MutableClock(now)
    demo_settings = make_test_settings(
        ENV="demo",
        SUPABASE_JWT_SECRET=SecretStr(_HS_SECRET),
        RATE_LIMIT_DEFAULT_PER_SEC=500,
    )
    auth_repo = FakeAuthRepository()
    tenant_a = uuid4()
    auth_repo.register_tenant(tenant_a, "PRBA", TenantKind.BANK)
    u_admin, u_analyst = uuid4(), uuid4()
    auth_repo.memberships[(tenant_a, u_admin, Role.BANK_ADMIN)] = ("Admin", True)
    auth_repo.memberships[(tenant_a, u_analyst, Role.ANALYST)] = ("Analyst", True)

    app_demo = create_app(demo_settings)
    app_demo.state.clock = clock
    app_demo.state.auth_repo = auth_repo
    app_demo.state.nonce_store = FakeNonceStore()
    app_demo.state.idempotency_store = FakeIdempotencyStore()
    app_demo.state.rate_limiter = InMemoryGcraRateLimiter()
    app_demo.state.jwks_verifier = JwksVerifier(settings=demo_settings, clock=clock)

    hdr_admin = {"Authorization": f"Bearer {_tok(u_admin, demo_settings, clock)}"}
    hdr_analyst = {"Authorization": f"Bearer {_tok(u_analyst, demo_settings, clock)}"}

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app_demo), base_url="http://test") as cli:
        for name in ("digital_arrest", "mule_ring", "kirana_fp_guard"):
            res = await cli.post(f"/v1/dev/scenarios/{name}:run", headers=hdr_admin)
            assert res.status_code == 200
            assert res.json()["passed"] is True

        assert (await cli.post("/v1/dev/scenarios/unknown_one:run", headers=hdr_admin)).status_code == 404
        assert (
            await cli.post("/v1/dev/scenarios/digital_arrest:run", headers=hdr_analyst)
        ).status_code == 403

    prod_settings = make_test_settings(
        ENV="prod",
        DEMO_ALLOW_CLOCK_OFFSET=False,
        CORS_ALLOWED_ORIGINS="https://console.prahari.example",
        PUBLIC_BASE_URL="https://api.prahari.example",
        SUPABASE_JWT_SECRET=SecretStr(_HS_SECRET),
    )
    app_prod = create_app(prod_settings)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_prod),
        base_url="https://api.prahari.example",
    ) as pcli:
        assert (await pcli.post("/v1/dev/scenarios/digital_arrest:run", headers=hdr_admin)).status_code == 404


def test_cli_scenario_and_replay_commands() -> None:
    """Verify CLI `scenario run` and `replay` commands execute cleanly."""
    runner = CliRunner()
    for name in ("digital_arrest", "mule_ring", "kirana_fp_guard"):
        res = runner.invoke(cli_app, ["scenario", "run", name])
        assert res.exit_code == 0
        assert "passed=True" in res.stdout

    rep = runner.invoke(cli_app, ["replay", "--events", "5", "--rate", "1000"])
    assert rep.exit_code == 0
    assert "replayed_events=5" in rep.stdout


async def test_retention_archive_dry_run_stub() -> None:
    """Exercise retention dry-run policy inspection with deterministic stub engine."""

    class _ScalarRes:
        def __init__(self, val: int) -> None:
            self._v = val

        def scalar_one(self) -> int:
            return self._v

    class _Conn:
        async def execute(self, *_a: Any, **_kw: Any) -> _ScalarRes:
            return _ScalarRes(3)

    class _Tx:
        async def __aenter__(self) -> _Conn:
            return _Conn()

        async def __aexit__(self, *_a: Any) -> None:
            return None

    eng: Any = SimpleNamespace(begin=_Tx)
    rep = await run_archive_dry_run(eng, now=datetime(2026, 12, 5, 10, 0, tzinfo=UTC))
    assert rep.dry_run is True
    assert len(rep.categories) == 6
    assert rep.categories[0].retain_forever is True
    assert rep.categories[0].eligible_count == 0
