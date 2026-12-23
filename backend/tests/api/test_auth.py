"""API tests T-AUTH-01 through T-AUTH-09 and OpenAPI anonymous-rejection walk."""

from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import Any
from uuid import UUID

import httpx
import jwt
import pytest
import respx
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr

from prahari.adapters.auth.rate_limit import InMemoryGcraRateLimiter
from prahari.api.idempotency import _canonical_request_hash
from prahari.application.admin_auth import IssueApiClientInput, issue_api_client
from prahari.client import SignedClient, SignedRequestInput, build_signed_headers
from prahari.core.clock import MutableClock
from prahari.domain.enums import Role, TenantKind
from prahari.main import create_app
from prahari.ports.auth import IdempotencyAcquireCmd
from tests.conftest import make_test_settings
from tests.factories.auth_fakes import (
    FakeAuthRepository,
    FakeIdempotencyStore,
    FakeNonceStore,
    RsaTestKeypair,
)
from tests.factories.db_rows import SEED_TENANT_PRBA, SEED_TENANT_PRBB

pytestmark = pytest.mark.api

BASE_NOW = datetime(2026, 12, 4, 12, 0, 0, tzinfo=UTC)
USER_ANALYST = UUID("01930000-0000-7000-8000-000000001001")
USER_ADMIN = UUID("01930000-0000-7000-8000-000000001002")


def _build_test_app(
    *,
    rate_limit_default_per_sec: int = 100,
    hs256_secret: str | None = None,
) -> tuple[Any, FakeAuthRepository, MutableClock, Any]:
    settings = make_test_settings(
        RATE_LIMIT_DEFAULT_PER_SEC=rate_limit_default_per_sec,
        SUPABASE_JWT_SECRET=SecretStr(hs256_secret) if hs256_secret else None,
    )
    app = create_app(settings)
    repo = FakeAuthRepository()
    repo.register_tenant(SEED_TENANT_PRBA, "PRBA", TenantKind.BANK)
    repo.register_tenant(SEED_TENANT_PRBB, "PRBB", TenantKind.BANK)
    clock = MutableClock(BASE_NOW)
    app.state.clock = clock
    app.state.auth_repo = repo
    app.state.nonce_store = FakeNonceStore()
    app.state.idempotency_store = FakeIdempotencyStore()
    app.state.rate_limiter = InMemoryGcraRateLimiter()
    return app, repo, clock, settings


async def test_t_auth_01_valid_jwt_via_jwks_and_kid_refresh() -> None:
    """T-AUTH-01: valid RS256 JWT verified via JWKS including refresh on unknown kid."""
    app, repo, clock, settings = _build_test_app()
    kp1 = RsaTestKeypair.generate("kid-1")
    kp2 = RsaTestKeypair.generate("kid-2")
    repo.memberships[(SEED_TENANT_PRBA, USER_ANALYST, Role.ANALYST)] = ("Analyst A", True)

    token1 = kp1.mint_jwt(sub=str(USER_ANALYST), iss=settings.effective_jwt_issuer, now=clock.now())
    token2 = kp2.mint_jwt(sub=str(USER_ANALYST), iss=settings.effective_jwt_issuer, now=clock.now())

    with respx.mock(assert_all_called=True) as mock_http:
        route = mock_http.get(settings.effective_jwks_url).mock(
            side_effect=[
                httpx.Response(200, json={"keys": [kp1.jwk_public]}),
                httpx.Response(200, json={"keys": [kp1.jwk_public, kp2.jwk_public]}),
            ]
        )
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            r1 = await client.get("/v1/me", headers={"Authorization": f"Bearer {token1}"})
            # Cached kid-1 does not trigger a second JWKS fetch
            r1_cached = await client.get("/v1/me", headers={"Authorization": f"Bearer {token1}"})
            # Unknown kid-2 triggers single-flight refresh
            r2 = await client.get("/v1/me", headers={"Authorization": f"Bearer {token2}"})

    assert route.call_count == 2
    assert r1.status_code == HTTPStatus.OK
    assert r1_cached.status_code == HTTPStatus.OK
    assert r2.status_code == HTTPStatus.OK
    assert r1.json()["tenant_code"] == "PRBA"
    assert r1.json()["roles"] == ["ANALYST"]
    assert "RateLimit-Limit" in r1.headers


async def test_t_auth_02_invalid_jwt_variants_rejected() -> None:
    """T-AUTH-02: expired, wrong aud/iss, alg=none, and unconfigured HS256 return 401."""
    app, repo, clock, settings = _build_test_app()
    kp = RsaTestKeypair.generate("kid-1")
    repo.memberships[(SEED_TENANT_PRBA, USER_ANALYST, Role.ANALYST)] = ("Analyst A", True)

    expired = kp.mint_jwt(
        sub=str(USER_ANALYST),
        iss=settings.effective_jwt_issuer,
        now=clock.now() - timedelta(minutes=20),
    )
    wrong_aud = kp.mint_jwt(
        sub=str(USER_ANALYST),
        iss=settings.effective_jwt_issuer,
        now=clock.now(),
        extra_claims={"aud": "wrong-aud"},
    )
    wrong_iss = kp.mint_jwt(
        sub=str(USER_ANALYST),
        iss="https://evil.example.test/auth/v1",
        now=clock.now(),
    )
    none_alg = jwt.encode(
        {
            "sub": str(USER_ANALYST),
            "iss": settings.effective_jwt_issuer,
            "aud": "authenticated",
            "exp": int((clock.now() + timedelta(minutes=10)).timestamp()),
        },
        key="",
        algorithm="none",
    )
    hs_token = jwt.encode(
        {
            "sub": str(USER_ANALYST),
            "iss": settings.effective_jwt_issuer,
            "aud": "authenticated",
            "exp": int((clock.now() + timedelta(minutes=10)).timestamp()),
        },
        key="legacy-secret-not-enabled-in-app",
        algorithm="HS256",
    )

    with respx.mock:
        mock_jwks = respx.get(settings.effective_jwks_url).mock(
            return_value=httpx.Response(200, json={"keys": [kp.jwk_public]})
        )
        assert mock_jwks is not None
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            for bad_tok in (expired, wrong_aud, wrong_iss, none_alg, hs_token):
                resp = await client.get("/v1/me", headers={"Authorization": f"Bearer {bad_tok}"})
                assert resp.status_code == HTTPStatus.UNAUTHORIZED


async def test_t_auth_03_roles_from_memberships_not_metadata_and_tenant_header() -> None:
    """T-AUTH-03: user_metadata role ignored; multi-tenant requires X-Prahari-Tenant."""
    app, repo, clock, settings = _build_test_app()
    kp = RsaTestKeypair.generate("kid-1")
    repo.memberships[(SEED_TENANT_PRBA, USER_ANALYST, Role.ANALYST)] = ("Analyst A", True)
    repo.memberships[(SEED_TENANT_PRBB, USER_ANALYST, Role.AUDITOR)] = ("Auditor B", True)

    spoofed_token = kp.mint_jwt(
        sub=str(USER_ANALYST),
        iss=settings.effective_jwt_issuer,
        now=clock.now(),
        extra_claims={"user_metadata": {"role": "PLATFORM_ADMIN"}, "app_metadata": {"role": "BANK_ADMIN"}},
    )

    with respx.mock:
        respx.get(settings.effective_jwks_url).mock(
            return_value=httpx.Response(200, json={"keys": [kp.jwk_public]})
        )
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            no_hdr = await client.get("/v1/me", headers={"Authorization": f"Bearer {spoofed_token}"})
            bad_hdr = await client.get(
                "/v1/me",
                headers={"Authorization": f"Bearer {spoofed_token}", "X-Prahari-Tenant": "PRBC"},
            )
            prba_me = await client.get(
                "/v1/me",
                headers={"Authorization": f"Bearer {spoofed_token}", "X-Prahari-Tenant": "PRBA"},
            )
            admin_try = await client.get(
                "/v1/admin/api-clients",
                headers={"Authorization": f"Bearer {spoofed_token}", "X-Prahari-Tenant": "PRBA"},
            )

    assert no_hdr.status_code == HTTPStatus.FORBIDDEN
    assert bad_hdr.status_code == HTTPStatus.FORBIDDEN
    assert prba_me.status_code == HTTPStatus.OK
    assert prba_me.json()["roles"] == ["ANALYST"]
    assert admin_try.status_code == HTTPStatus.FORBIDDEN


async def test_t_auth_04_05_06_07_machine_auth_scopes_and_cross_tenant_404() -> None:
    """T-AUTH-04..07: SignedClient happy path, bad sig/skew/nonce/revoked 401, scope 403, cross-tenant 404."""
    app, repo, clock, settings = _build_test_app()
    issued_a = await issue_api_client(
        repo=repo,
        settings=settings,
        clock=clock,
        params=IssueApiClientInput(
            tenant_id=SEED_TENANT_PRBA,
            name="bank-admin-a",
            scopes=["admin:api_clients", "admin:users"],
            allowed_ips=None,
            created_by=USER_ADMIN,
        ),
    )
    issued_b = await issue_api_client(
        repo=repo,
        settings=settings,
        clock=clock,
        params=IssueApiClientInput(
            tenant_id=SEED_TENANT_PRBB,
            name="bank-client-b",
            scopes=["payments:score"],
            allowed_ips=None,
            created_by=USER_ADMIN,
        ),
    )
    secret_a = base64.b64decode(issued_a.signing_secret_b64)
    secret_b = base64.b64decode(issued_b.signing_secret_b64)

    async with SignedClient(
        base_url="http://test",
        api_key=issued_a.api_key,
        signing_secret=secret_a,
        transport=ASGITransport(app=app),
        clock=clock,
    ) as client_a:
        me = await client_a.get("/v1/me")
        assert me.status_code == HTTPStatus.OK
        assert me.json()["kind"] == "API_CLIENT"

        # T-AUTH-04: create a second client via API
        created = await client_a.post(
            "/v1/admin/api-clients",
            json_body={"name": "core-feed", "scopes": ["ingest:write"]},
            idempotency_key="idem-create-client-1",
        )
        assert created.status_code == HTTPStatus.CREATED
        assert created.json()["api_key"].startswith("prk_test_")

        # T-AUTH-07: cross-tenant revoke returns 404 (not 403)
        cross = await client_a.post(
            f"/v1/admin/api-clients/{issued_b.summary.id}:revoke",
            idempotency_key="idem-revoke-cross-1",
        )
        assert cross.status_code == HTTPStatus.NOT_FOUND

    # T-AUTH-06: client B lacks admin:api_clients -> 403
    async with SignedClient(
        base_url="http://test",
        api_key=issued_b.api_key,
        signing_secret=secret_b,
        transport=ASGITransport(app=app),
        clock=clock,
    ) as client_b:
        forbidden = await client_b.get("/v1/admin/api-clients")
        assert forbidden.status_code == HTTPStatus.FORBIDDEN

    # T-AUTH-05: bad signature, skewed timestamp, replayed nonce, revoked key -> 401
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as raw_client:
        good_headers = build_signed_headers(
            SignedRequestInput(
                api_key=issued_a.api_key,
                signing_secret=secret_a,
                method="GET",
                url_or_path="/v1/me",
                nonce="fixed-nonce-value-123456",
                clock=clock,
            )
        )
        bad_sig = {**good_headers, "X-Prahari-Signature": "0" * 64}
        assert (await raw_client.get("/v1/me", headers=bad_sig)).status_code == HTTPStatus.UNAUTHORIZED

        skewed = build_signed_headers(
            SignedRequestInput(
                api_key=issued_a.api_key,
                signing_secret=secret_a,
                method="GET",
                url_or_path="/v1/me",
                timestamp=int(clock.now().timestamp()) - 301,
                nonce="skewed-nonce-value-1234",
                clock=clock,
            )
        )
        assert (await raw_client.get("/v1/me", headers=skewed)).status_code == HTTPStatus.UNAUTHORIZED

        assert (await raw_client.get("/v1/me", headers=good_headers)).status_code == HTTPStatus.OK
        # Replayed nonce rejected
        assert (await raw_client.get("/v1/me", headers=good_headers)).status_code == HTTPStatus.UNAUTHORIZED

        # Revoke client_a and ensure subsequent calls return 401
        await repo.revoke_api_client(
            tenant_id=SEED_TENANT_PRBA,
            client_id=issued_a.summary.id,
            revoked_at=clock.now(),
            revoked_by="test-admin",
        )
        after_revoke = build_signed_headers(
            SignedRequestInput(
                api_key=issued_a.api_key,
                signing_secret=secret_a,
                method="GET",
                url_or_path="/v1/me",
                nonce="post-revoke-nonce-12345",
                clock=clock,
            )
        )
        assert (await raw_client.get("/v1/me", headers=after_revoke)).status_code == HTTPStatus.UNAUTHORIZED


async def test_t_auth_08_rate_limit_429_and_headers() -> None:
    """T-AUTH-08: exceeding GCRA rate limit returns 429 with Retry-After and RateLimit-* headers."""
    app, repo, clock, settings = _build_test_app(rate_limit_default_per_sec=1)
    kp = RsaTestKeypair.generate("kid-1")
    repo.memberships[(SEED_TENANT_PRBA, USER_ANALYST, Role.ANALYST)] = ("Analyst A", True)
    tok = kp.mint_jwt(sub=str(USER_ANALYST), iss=settings.effective_jwt_issuer, now=clock.now())

    with respx.mock:
        respx.get(settings.effective_jwks_url).mock(
            return_value=httpx.Response(200, json={"keys": [kp.jwk_public]})
        )
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # rate=1, burst=2 -> 1st and 2nd succeed, 3rd returns 429
            r1 = await client.get("/v1/me", headers={"Authorization": f"Bearer {tok}"})
            r2 = await client.get("/v1/me", headers={"Authorization": f"Bearer {tok}"})
            r3 = await client.get("/v1/me", headers={"Authorization": f"Bearer {tok}"})

    assert r1.status_code == HTTPStatus.OK
    assert r2.status_code == HTTPStatus.OK
    assert r3.status_code == HTTPStatus.TOO_MANY_REQUESTS
    assert int(r3.headers["retry-after"]) >= 1
    assert "ratelimit-limit" in r3.headers


async def test_t_auth_09_idempotency_replay_conflict_and_in_progress() -> None:
    """T-AUTH-09: idempotent replay returns stored response; conflict and in-progress return 409."""
    app, repo, clock, settings = _build_test_app()
    kp = RsaTestKeypair.generate("kid-1")
    repo.memberships[(SEED_TENANT_PRBA, USER_ADMIN, Role.BANK_ADMIN)] = ("Admin A", True)
    tok = kp.mint_jwt(sub=str(USER_ADMIN), iss=settings.effective_jwt_issuer, now=clock.now())
    payload = {
        "user_id": str(USER_ANALYST),
        "role": "ANALYST",
        "display_name": "New Analyst",
        "active": True,
    }
    different_payload = {**payload, "display_name": "Different Name"}

    with respx.mock:
        respx.get(settings.effective_jwks_url).mock(
            return_value=httpx.Response(200, json={"keys": [kp.jwk_public]})
        )
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            first = await client.post(
                "/v1/admin/memberships",
                json=payload,
                headers={"Authorization": f"Bearer {tok}", "Idempotency-Key": "idem-member-001"},
            )
            replay = await client.post(
                "/v1/admin/memberships",
                json=payload,
                headers={"Authorization": f"Bearer {tok}", "Idempotency-Key": "idem-member-001"},
            )
            conflict = await client.post(
                "/v1/admin/memberships",
                json=different_payload,
                headers={"Authorization": f"Bearer {tok}", "Idempotency-Key": "idem-member-001"},
            )

            # Seed IN_PROGRESS entry manually
            req_hash = _canonical_request_hash("POST", "/v1/admin/memberships", payload)
            await app.state.idempotency_store.acquire(
                IdempotencyAcquireCmd(
                    tenant_id=SEED_TENANT_PRBA,
                    principal_id=f"user:{USER_ADMIN}",
                    key="idem-in-progress-1",
                    method="POST",
                    path="/v1/admin/memberships",
                    request_hash=req_hash,
                    now=clock.now(),
                    expires_at=clock.now() + timedelta(hours=24),
                )
            )
            in_prog = await client.post(
                "/v1/admin/memberships",
                json=payload,
                headers={"Authorization": f"Bearer {tok}", "Idempotency-Key": "idem-in-progress-1"},
            )
            missing_key = await client.post(
                "/v1/admin/memberships",
                json=payload,
                headers={"Authorization": f"Bearer {tok}"},
            )

    assert first.status_code == HTTPStatus.CREATED
    assert replay.status_code == HTTPStatus.CREATED
    assert replay.headers.get("idempotent-replayed") == "true"
    assert replay.json() == first.json()
    assert conflict.status_code == HTTPStatus.CONFLICT
    assert conflict.json()["type"] == "urn:prahari:problem:idempotency_conflict"
    assert in_prog.status_code == HTTPStatus.CONFLICT
    assert in_prog.json()["type"] == "urn:prahari:problem:idempotency_in_progress"
    assert missing_key.status_code == HTTPStatus.UNPROCESSABLE_ENTITY


async def test_all_non_health_openapi_routes_reject_anonymous() -> None:
    """Walk all OpenAPI routes and verify every protected route rejects anonymous requests with 401."""
    app, _repo, _clock, _settings = _build_test_app()
    schema = app.openapi()
    public_routes = {("/health/live", "get"), ("/health/ready", "get"), ("/version", "get")}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        for path, methods in schema["paths"].items():
            for method in methods:
                if (path, method.lower()) in public_routes:
                    continue
                concrete_path = path.replace("{client_id}", str(SEED_TENANT_PRBA))
                resp = await client.request(method.upper(), concrete_path)
                msg = f"Route {method.upper()} {path} did not reject anonymous request"
                assert resp.status_code == HTTPStatus.UNAUTHORIZED, msg
