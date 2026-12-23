"""API & CLI tests for dev scenarios, ENV=prod unmounting, and replay CLI (Phase B13)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import httpx
import jwt as pyjwt
from pydantic import SecretStr
from typer.testing import CliRunner

from prahari.adapters.auth.rate_limit import InMemoryGcraRateLimiter
from prahari.adapters.db.retention import retention_policy_from_settings, run_archive_dry_run
from prahari.api.security import JwksVerifier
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
    # Measured, not assumed: 5 runs round-robin over 3 scenarios, all of which pass.
    assert "passed=5 failed=0" in rep.stdout
    assert "'digital_arrest': 2, 'mule_ring': 2, 'kirana_fp_guard': 1" in rep.stdout


async def test_retention_dry_run_uses_the_purge_windows_and_predicates() -> None:
    """The dry run must count exactly what PostgresRetentionPurger.purge would delete.

    Previously the report used its own 30/7/1-day windows and counted only SUCCEEDED jobs by
    `created_at`, so it disagreed with the purge (7 d outbox, 14 d SUCCEEDED+DEAD jobs by
    `finished_at`, idempotency keys by `expires_at`) and skipped revoked tokens entirely.
    """
    tenant = UUID("00000000-0000-7000-8000-000000000001")
    statements: list[str] = []

    class _Res:
        def scalar_one(self) -> int:
            return 3

        def scalars(self) -> list[UUID]:
            return [tenant]

    class _Conn:
        async def execute(self, stmt: Any, *_a: Any, **_kw: Any) -> _Res:
            statements.append(str(stmt.compile(compile_kwargs={"literal_binds": True})))
            return _Res()

    class _Tx:
        async def __aenter__(self) -> _Conn:
            return _Conn()

        async def __aexit__(self, *_a: Any) -> None:
            return None

    settings = make_test_settings()
    eng: Any = SimpleNamespace(begin=_Tx)
    now = datetime(2026, 12, 13, 10, 0, tzinfo=UTC)
    rep = await run_archive_dry_run(eng, now=now, policy=retention_policy_from_settings(settings))
    cats = {c.category: c for c in rep.categories}
    assert rep.dry_run is True
    assert set(cats) == {
        "audit_events",
        "evidence_records",
        "idempotency_keys",
        "request_nonces",
        "published_outbox",
        "finished_jobs",
        "revoked_tokens",
    }
    assert cats["audit_events"].retain_forever is True
    assert cats["audit_events"].eligible_count == 0
    assert cats["published_outbox"].cutoff == now - timedelta(days=settings.RETENTION_OUTBOX_DAYS)
    assert cats["finished_jobs"].cutoff == now - timedelta(days=settings.RETENTION_JOBS_DAYS)
    assert cats["request_nonces"].cutoff == now - timedelta(hours=settings.RETENTION_NONCE_HOURS)
    assert cats["idempotency_keys"].eligible_count == 3  # counted per tenant, like the purge
    sql = "\n".join(statements)
    assert "prahari.jobs.status IN ('SUCCEEDED', 'DEAD')" in sql
    assert "prahari.jobs.finished_at <" in sql
    assert "prahari.idempotency_keys.expires_at <" in sql
    assert "prahari.revoked_tokens.expires_at <" in sql
    assert "created_at" not in sql
