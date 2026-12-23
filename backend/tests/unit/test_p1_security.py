"""P1 security fixes: proxy-aware API-key IP allowlist (item 10) and JWKS stale-on-error (item 16)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm
from starlette.requests import Request

from prahari.adapters.db.repositories.holds_repo import _row_to_notice
from prahari.api.security import JwksVerifier, _check_allowed_ip
from prahari.core.clock import MutableClock
from prahari.core.crypto import AesGcmKeyring, CryptoTamperError
from prahari.core.errors import DependencyUnavailableError, UnauthenticatedError
from tests.conftest import make_test_settings

NOW = datetime(2026, 12, 5, 10, 0, tzinfo=UTC)


def _request(peer: str, resolved: str | None) -> Request:
    scope: dict[str, Any] = {"type": "http", "headers": [], "client": (peer, 5000), "state": {}}
    if resolved is not None:
        scope["state"]["client_ip"] = resolved
    return Request(scope)


def test_ip_allowlist_checks_the_resolved_client_not_the_proxy() -> None:
    allow = ("203.0.113.0/24",)
    # Behind a trusted proxy: the peer is the proxy, the resolved client is the real caller.
    _check_allowed_ip(_request("10.0.0.5", "203.0.113.7"), allow)
    with pytest.raises(UnauthenticatedError):
        _check_allowed_ip(_request("203.0.113.9", "198.51.100.1"), allow)
    # Without the middleware (no resolved IP) the socket peer is used.
    _check_allowed_ip(_request("203.0.113.9", None), allow)
    # A malformed CIDR in stored config denies rather than erroring.
    with pytest.raises(UnauthenticatedError):
        _check_allowed_ip(_request("203.0.113.9", None), ("not-a-cidr",))


class _FlakyJwks:
    def __init__(self, jwk: dict[str, Any]) -> None:
        self.jwk = jwk
        self.fail = False
        self.calls = 0

    def handler(self, _request: httpx.Request) -> httpx.Response:
        self.calls += 1
        if self.fail:
            return httpx.Response(503)
        return httpx.Response(200, json={"keys": [self.jwk]})


async def test_jwks_outage_serves_last_good_keys_then_fails_closed_with_503() -> None:
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = json.loads(RSAAlgorithm.to_jwk(private.public_key()))
    jwk.update({"kid": "k1", "alg": "RS256", "use": "sig"})
    idp = _FlakyJwks(jwk)
    settings = make_test_settings()
    clock = MutableClock(NOW)
    verifier = JwksVerifier(
        settings=settings,
        clock=clock,
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(idp.handler)),
    )

    def token() -> str:
        now = clock.now()
        claims = {
            "sub": "00000000-0000-7000-8000-000000000001",
            "iss": settings.effective_jwt_issuer,
            "aud": settings.SUPABASE_JWT_AUDIENCE,
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(hours=1)).timestamp()),
        }
        return jwt.encode(claims, private, algorithm="RS256", headers={"kid": "k1"})

    assert (await verifier.verify(token()))["sub"].endswith("1")
    assert idp.calls == 1

    # Cache TTL passes and the IdP starts failing: verification keeps working on stale keys.
    idp.fail = True
    clock.advance(timedelta(minutes=11))
    assert (await verifier.verify(token()))["sub"].endswith("1")
    calls_after_failure = idp.calls
    # Within the retry back-off the IdP is not hammered on every request.
    clock.advance(timedelta(seconds=5))
    await verifier.verify(token())
    assert idp.calls == calls_after_failure

    # Past the maximum staleness the verifier fails closed, as a retryable 503.
    clock.advance(timedelta(hours=7))
    with pytest.raises(DependencyUnavailableError):
        await verifier.verify(token())

    # IdP recovers: fresh keys are fetched and verification resumes.
    idp.fail = False
    clock.advance(timedelta(minutes=1))
    assert (await verifier.verify(token()))["sub"].endswith("1")


async def test_jwks_unreachable_on_cold_start_is_503_not_401() -> None:
    def down(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    settings = make_test_settings()
    verifier = JwksVerifier(
        settings=settings,
        clock=MutableClock(NOW),
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(down)),
    )
    tok = jwt.encode(
        {"sub": "x", "iss": "i", "aud": "a", "exp": int(NOW.timestamp()) + 60},
        private,
        algorithm="RS256",
        headers={"kid": "k1"},
    )
    with pytest.raises(DependencyUnavailableError):
        await verifier.verify(tok)


def test_notice_body_without_tenant_aad_is_rejected_not_silently_decrypted() -> None:
    """P1 item 12: a blob not bound to this tenant (e.g. copied from another) must fail closed."""

    keyring = AesGcmKeyring({"k1": b"\x07" * 32}, "k1")
    tenant, other = uuid4(), uuid4()
    base = {
        "id": uuid4(),
        "tenant_id": tenant,
        "customer_id": uuid4(),
        "hold_id": uuid4(),
        "decision_id": None,
        "template_id": "HOLD_PLACED_AMOUNT",
        "template_version": "1.0.0",
        "template_sha256": "x",
        "language": "en",
        "channel": "IN_APP",
        "due_at": NOW,
        "sent_at": None,
        "delivery_status": "SIMULATED",
        "created_at": NOW,
    }
    good = SimpleNamespace(**base, rendered_body_enc=keyring.encrypt("body", aad=str(tenant).encode()))
    assert _row_to_notice(good, keyring).body == "body"
    for blob in (keyring.encrypt("body"), keyring.encrypt("body", aad=str(other).encode())):
        with pytest.raises(CryptoTamperError):
            _row_to_notice(SimpleNamespace(**base, rendered_body_enc=blob), keyring)
