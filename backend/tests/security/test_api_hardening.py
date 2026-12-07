"""Milestone 3 API security tests: pre-auth rate limit, JWKS cooldown, SSRF redirects, CSV & validation."""

from __future__ import annotations

from datetime import UTC, datetime
from http import HTTPStatus
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
import respx
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr

from prahari.adapters.auth.rate_limit import InMemoryGcraRateLimiter
from prahari.adapters.notify.webhook import SsrfBlockedError, WebhookDispatch, WebhookSender
from prahari.api.middleware.proxy_tls import resolve_client_ip_and_scheme
from prahari.api.v1.holds import _sanitize_csv_cell
from prahari.core.clock import MutableClock
from prahari.domain.enums import Role, TenantKind
from prahari.main import create_app
from tests.conftest import make_test_settings
from tests.factories.auth_fakes import (
    FakeAuthRepository,
    FakeIdempotencyStore,
    FakeNonceStore,
    RsaTestKeypair,
)

BASE_NOW = datetime(2026, 12, 5, 12, 0, 0, tzinfo=UTC)


async def test_preauth_rate_limiting_blocks_unauthenticated_floods() -> None:
    """SEC-007: Unauthenticated floods trigger 429 pre-auth rate limit before hitting JWKS/DB."""
    settings = make_test_settings(RATE_LIMIT_PREAUTH_PER_SEC=2)
    app = create_app(settings)
    app.state.clock = MutableClock(BASE_NOW)
    app.state.rate_limiter = InMemoryGcraRateLimiter()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as cli:
        statuses = []
        for _ in range(6):
            r = await cli.get("/v1/me", headers={"Authorization": "Bearer invalid.jwt.token"})
            statuses.append(r.status_code)
    assert HTTPStatus.TOO_MANY_REQUESTS in statuses


async def test_jwks_unknown_kid_refresh_cooldown_prevents_amplification() -> None:
    """SEC-007: Repeated unknown kid values are capped within refresh window to prevent JWKS DoS."""
    settings = make_test_settings(RATE_LIMIT_PREAUTH_PER_SEC=200)
    app = create_app(settings)
    clock = MutableClock(BASE_NOW)
    app.state.clock = clock
    repo = FakeAuthRepository()
    t_id = uuid4()
    u_id = uuid4()
    repo.register_tenant(t_id, "PRBA", TenantKind.BANK)
    repo.memberships[(t_id, u_id, Role.ANALYST)] = ("Analyst", True)
    app.state.auth_repo = repo
    app.state.nonce_store = FakeNonceStore()
    app.state.idempotency_store = FakeIdempotencyStore()
    app.state.rate_limiter = InMemoryGcraRateLimiter()

    kp_real = RsaTestKeypair.generate("real-kid")
    with respx.mock(assert_all_called=False) as mock_http:
        route = mock_http.get(settings.effective_jwks_url).mock(
            return_value=httpx.Response(200, json={"keys": [kp_real.jwk_public]})
        )
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as cli:
            for idx in range(8):
                bad_kp = RsaTestKeypair.generate(f"attacker-kid-{idx}")
                tok = bad_kp.mint_jwt(
                    sub=str(u_id),
                    iss=settings.effective_jwt_issuer,
                    now=clock.now(),
                )
                r = await cli.get("/v1/me", headers={"Authorization": f"Bearer {tok}"})
                assert r.status_code == HTTPStatus.UNAUTHORIZED
        assert route.call_count <= 3


async def test_webhook_blocks_http_redirects_against_ssrf_bypass() -> None:
    """SEC-011: WebhookSender rejects 3xx redirects so target cannot redirect to loopback/metadata IP."""
    transport = httpx.MockTransport(
        lambda _req: httpx.Response(302, headers={"Location": "http://169.254.169.254/latest/meta-data/"})
    )
    async with httpx.AsyncClient(transport=transport, follow_redirects=False) as client:
        sender = WebhookSender(
            env="prod",
            http_client=client,
            resolver=lambda _host: ["93.184.216.34"],
        )
        with pytest.raises(SsrfBlockedError, match="redirects are forbidden"):
            await sender.send(
                WebhookDispatch(
                    event_id=uuid4(),
                    event_type="hold.placed",
                    created_at=BASE_NOW,
                    tenant_code="PRBA",
                    data={"hold_id": "h-1"},
                    target_url="https://hooks.bank.example/prahari",
                    secret=b"s" * 32,
                )
            )


def test_csv_formula_injection_neutralized() -> None:
    """SEC-011: Leading formula characters are escaped with single quote in CSV cells."""
    assert _sanitize_csv_cell("=CMD('calc')") == "'=CMD('calc')"
    assert _sanitize_csv_cell("+1+1") == "'+1+1"
    assert _sanitize_csv_cell("-2+3") == "'-2+3"
    assert _sanitize_csv_cell("@SUM(A1:A2)") == "'@SUM(A1:A2)"
    assert _sanitize_csv_cell("NORMAL_TEXT") == "NORMAL_TEXT"
    assert _sanitize_csv_cell(42) == 42


async def test_oversized_body_and_extra_fields_and_headers() -> None:
    """Verify 413 body limit, strict extra='forbid' validation, and security headers."""
    settings = make_test_settings(MAX_BODY_BYTES=2048)
    app = create_app(settings)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as cli:
        big = await cli.post(
            "/v1/holds",
            content=b"{" + b"a" * 3000 + b"}",
            headers={"Content-Type": "application/json"},
        )
        assert big.status_code == HTTPStatus.REQUEST_ENTITY_TOO_LARGE
        assert big.headers.get("x-content-type-options") == "nosniff"
        assert big.headers.get("x-frame-options") == "DENY"
        assert big.headers.get("cache-control") == "no-store"
        assert "default-src 'none'" in (big.headers.get("content-security-policy") or "")
        assert "geolocation=()" in (big.headers.get("permissions-policy") or "")


async def test_trusted_proxy_headers_https_enforcement_and_spoof_resistance() -> None:
    """Reject spoofed X-Forwarded-* from untrusted peers and enforce HTTPS when enabled."""
    cfg = make_test_settings(TRUSTED_PROXY_CIDRS="10.0.0.0/8,127.0.0.1/32")
    untrusted_req = SimpleNamespace(
        client=SimpleNamespace(host="198.51.100.42"),
        url=SimpleNamespace(scheme="http"),
        headers={"X-Forwarded-For": "203.0.113.9", "X-Forwarded-Proto": "https"},
    )
    ip_u, scheme_u = resolve_client_ip_and_scheme(untrusted_req, cfg.trusted_proxy_networks)  # type: ignore[arg-type]
    assert ip_u == "198.51.100.42"
    assert scheme_u == "http"

    trusted_req = SimpleNamespace(
        client=SimpleNamespace(host="127.0.0.1"),
        url=SimpleNamespace(scheme="http"),
        headers={"X-Forwarded-For": "198.51.100.1, 203.0.113.77, 10.1.2.3", "X-Forwarded-Proto": "https"},
    )
    ip_t, scheme_t = resolve_client_ip_and_scheme(trusted_req, cfg.trusted_proxy_networks)  # type: ignore[arg-type]
    assert ip_t == "203.0.113.77"
    assert scheme_t == "https"

    prod_tls = make_test_settings(
        ENV="prod",
        PUBLIC_BASE_URL="https://api.prahari.example",
        CORS_ALLOWED_ORIGINS="https://app.prahari.example",
        TRUSTED_PROXY_CIDRS="10.0.0.0/8",
        REQUIRE_PRIVILEGED_MFA=True,
    )
    app = create_app(prod_tls)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://api.prahari.example") as cli:
        # Health endpoints stay reachable for local orchestrator probes
        live = await cli.get("/health/live")
        assert live.status_code == HTTPStatus.OK
        # Plain HTTP request from untrusted peer spoofing X-Forwarded-Proto: https is rejected (403)
        denied = await cli.get(
            "/v1/me",
            headers={"X-Forwarded-Proto": "https", "Authorization": "Bearer fake.jwt.token"},
        )
        assert denied.status_code == HTTPStatus.FORBIDDEN
        assert denied.json()["type"] == "urn:prahari:problem:https_required"
        assert "max-age=31536000" in (denied.headers.get("strict-transport-security") or "")

    # Trusted proxy peer (127.0.0.1/32) terminating TLS passes X-Forwarded-Proto: https cleanly
    prod_proxied = make_test_settings(
        ENV="prod",
        PUBLIC_BASE_URL="https://api.prahari.example",
        CORS_ALLOWED_ORIGINS="https://app.prahari.example",
        TRUSTED_PROXY_CIDRS="127.0.0.1/32",
    )
    app_proxied = create_app(prod_proxied)
    async with AsyncClient(
        transport=ASGITransport(app=app_proxied),
        base_url="http://api.prahari.example",
    ) as proxied_cli:
        proxied_ok = await proxied_cli.get(
            "/v1/me",
            headers={"X-Forwarded-Proto": "https", "Authorization": "Bearer fake.jwt.token"},
        )
        assert proxied_ok.status_code == HTTPStatus.UNAUTHORIZED

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="https://api.prahari.example"
    ) as tls_cli:
        https_res = await tls_cli.get("/v1/me", headers={"Authorization": "Bearer fake.jwt.token"})
        assert https_res.status_code == HTTPStatus.UNAUTHORIZED
        assert "max-age=31536000" in (https_res.headers.get("strict-transport-security") or "")

    with pytest.raises(ValueError, match="ENFORCE_HTTPS"):
        make_test_settings(
            ENV="prod",
            PUBLIC_BASE_URL="https://api.prahari.example",
            CORS_ALLOWED_ORIGINS="https://app.prahari.example",
            ENFORCE_HTTPS=False,
        )
    with pytest.raises(ValueError, match="REQUIRE_PRIVILEGED_MFA"):
        make_test_settings(
            ENV="prod",
            PUBLIC_BASE_URL="https://api.prahari.example",
            CORS_ALLOWED_ORIGINS="https://app.prahari.example",
            REQUIRE_PRIVILEGED_MFA=False,
            SUPABASE_JWT_SECRET=SecretStr("x" * 32),
        )
