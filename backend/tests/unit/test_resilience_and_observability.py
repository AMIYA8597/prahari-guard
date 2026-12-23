"""Milestones 9 & 10 resilience, degradation fallback, and observability tests."""

from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx
import jwt as pyjwt
from pydantic import SecretStr

from prahari.adapters.auth.rate_limit import InMemoryGcraRateLimiter
from prahari.adapters.features.memory import InMemoryFeatureStore
from prahari.adapters.features.resilient import ResilientFeatureStore
from prahari.api.security import JwksVerifier
from prahari.application.admin_auth import IssueApiClientInput, issue_api_client
from prahari.client import SignedClient
from prahari.core.clock import MutableClock
from prahari.core.crypto import BlindIndexer
from prahari.core.logging import (
    bind_log_context,
    clear_log_context,
    redact_pii_processor,
    redact_text,
)
from prahari.domain.authz import BANK_MACHINE_SCOPES
from prahari.domain.enums import IdentifierType, Role, TenantKind
from prahari.main import create_app
from prahari.ports.auth import UpsertMembershipCmd
from prahari.ports.feature_store import FeatureReadQuery, FeatureReadResult, FeatureStore
from tests.conftest import make_test_settings
from tests.factories.auth_fakes import FakeAuthRepository, FakeIdempotencyStore, FakeNonceStore
from tests.factories.payments_fakes import InMemoryPaymentsRepository

_HS_SECRET = "resilience-obs-secret-32-bytes-minimum!"  # noqa: S105  # pragma: allowlist secret


class _BrokenFeatureStore(InMemoryFeatureStore):
    async def read_scoring_features(self, query: FeatureReadQuery) -> FeatureReadResult:
        del query
        msg = "simulated redis feature store timeout"
        raise TimeoutError(msg)


def _mint(uid: UUID, settings: Any, now: datetime, *, exp_delta: timedelta) -> str:
    return str(
        pyjwt.encode(
            {
                "sub": str(uid),
                "aud": settings.SUPABASE_JWT_AUDIENCE,
                "iss": settings.effective_jwt_issuer,
                "jti": str(uuid4()),
                "iat": int(now.timestamp()),
                "nbf": int(now.timestamp()),
                "exp": int((now + exp_delta).timestamp()),
            },
            _HS_SECRET,
            algorithm="HS256",
        )
    )


async def test_scoring_degrades_gracefully_when_feature_store_times_out() -> None:
    now = datetime(2026, 12, 5, 14, 0, tzinfo=UTC)
    clock = MutableClock(now)
    settings = make_test_settings(
        SUPABASE_JWT_SECRET=SecretStr(_HS_SECRET),
        RATE_LIMIT_DEFAULT_PER_SEC=500,
    )
    auth_repo = FakeAuthRepository()
    tid, uid = uuid4(), uuid4()
    auth_repo.register_tenant(tid, "PRBA", TenantKind.BANK)
    await auth_repo.upsert_membership(
        UpsertMembershipCmd(
            tenant_id=tid,
            user_id=uid,
            role=Role.BANK_ADMIN,
            display_name="Bank Admin",
            active=True,
            created_at=now,
            changed_by="test-admin",
        )
    )
    issued = await issue_api_client(
        repo=auth_repo,
        settings=settings,
        clock=clock,
        params=IssueApiClientInput(
            tenant_id=tid,
            name="resilience-scorer",
            scopes=sorted(BANK_MACHINE_SCOPES),
            allowed_ips=None,
            created_by=uid,
            environment="test",
        ),
    )

    blind = BlindIndexer(settings.blind_index_key_bytes)
    pay_repo = InMemoryPaymentsRepository(cursor_signing_key=settings.cursor_signing_key_bytes)
    pay_repo.seed_customer_account(
        tenant_id=tid,
        external_ref="CIF-RES-1",
        account_bidx=blind.digest(IdentifierType.ACCOUNT, "PRBA0000001:100000009"),
        meta={"birth_year": 1990, "preferred_language": "en"},
    )
    resilient_store: FeatureStore = ResilientFeatureStore(
        primary=_BrokenFeatureStore(),
        fallback=None,
        timeout_ms=25,
    )

    app = create_app(settings)
    app.state.clock = clock
    app.state.auth_repo = auth_repo
    app.state.nonce_store = FakeNonceStore()
    app.state.idempotency_store = FakeIdempotencyStore()
    app.state.rate_limiter = InMemoryGcraRateLimiter()
    app.state.jwks_verifier = JwksVerifier(settings=settings, clock=clock)
    app.state.feature_store = resilient_store
    app.state.payments_repo = pay_repo

    async with SignedClient(
        base_url="http://test",
        api_key=issued.api_key,
        signing_secret=base64.b64decode(issued.signing_secret_b64),
        clock=clock,
        transport=httpx.ASGITransport(app=app),
    ) as client:
        r = await client.post(
            "/v1/payments/score",
            json_body={
                "txn_ref": "RES-TXN-1",
                "rail": "UPI",
                "initiated_at": now.isoformat(),
                "payer": {"account_ref": "PRBA0000001:100000009", "customer_ref": "CIF-RES-1"},
                "payee": {"kind": "VPA", "vpa": "demo@prbb", "verified_merchant": False},
                "amount_paise": 500_000,
                "channel": "MOBILE_APP",
                "session": {
                    "device_id": "dev-res-1",
                    "new_device": False,
                    "on_active_call": True,
                    "screen_share_active": False,
                    "remote_access_app_present": False,
                },
            },
            idempotency_key="res-score-1",
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["degraded"] is True
        assert 0.0 <= body["payer_risk"]["score"] <= 1.0


async def test_request_id_correlation_metrics_and_expired_jwt_rejection() -> None:
    now = datetime(2026, 12, 5, 14, 0, tzinfo=UTC)
    clock = MutableClock(now)
    settings = make_test_settings(
        SUPABASE_JWT_SECRET=SecretStr(_HS_SECRET),
        METRICS_TOKEN=SecretStr("metrics-secret-token-1234"),
    )
    auth_repo = FakeAuthRepository()
    tid, uid = uuid4(), uuid4()
    auth_repo.register_tenant(tid, "PRBA", TenantKind.BANK)
    await auth_repo.upsert_membership(
        UpsertMembershipCmd(
            tenant_id=tid,
            user_id=uid,
            role=Role.ANALYST,
            display_name="Analyst",
            active=True,
            created_at=now,
            changed_by="test-admin",
        )
    )
    app = create_app(settings)
    app.state.clock = clock
    app.state.auth_repo = auth_repo
    app.state.nonce_store = FakeNonceStore()
    app.state.idempotency_store = FakeIdempotencyStore()
    app.state.rate_limiter = InMemoryGcraRateLimiter()
    app.state.jwks_verifier = JwksVerifier(settings=settings, clock=clock)

    expired_jwt = _mint(uid, settings, now, exp_delta=timedelta(minutes=-5))

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        r_live = await client.get("/health/live", headers={"X-Request-Id": "req-corr-001"})
        assert r_live.status_code == 200
        assert r_live.headers.get("x-request-id") == "req-corr-001"

        r_exp = await client.get("/v1/me", headers={"Authorization": f"Bearer {expired_jwt}"})
        assert r_exp.status_code == 401

        r_metrics = await client.get(
            "/metrics",
            headers={"Authorization": "Bearer metrics-secret-token-1234"},
        )
        assert r_metrics.status_code == 200
        assert (
            "http_requests_total" in r_metrics.text or "process_" in r_metrics.text or "#" in r_metrics.text
        )


def test_structlog_pii_redactor_strips_secrets_and_personal_data() -> None:
    bind_log_context(request_id="req-log-1", tenant_code="PRBA", principal_type="USER")
    try:
        raw_msg = "Customer mobile 9876543210 bearer eyJhbGciOiJIUzI1NiJ9.aaa.bbb paid account 123456789012"
        redacted = redact_text(raw_msg)
        assert "9876543210" not in redacted
        assert "eyJhbGciOiJIUzI1NiJ9" not in redacted

        event = redact_pii_processor(
            None,
            "info",
            {
                "event": "test_event",
                "authorization": "Bearer top-secret-token",
                "full_name": "Fictional Payer Alpha",
                "note": "Contact 9876543210",
            },
        )
        assert event["authorization"] == "[REDACTED]"
        assert event["full_name"] == "[REDACTED]"
        assert "9876543210" not in str(event["note"])
    finally:
        clear_log_context()
