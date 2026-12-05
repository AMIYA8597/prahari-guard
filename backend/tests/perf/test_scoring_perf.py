"""Local scoring latency benchmark (T-PAY-13: p95 server latency < 30 ms)."""

from __future__ import annotations

import base64
import math
from datetime import UTC, datetime
from uuid import uuid4

import httpx
import pytest

from prahari.adapters.auth.rate_limit import InMemoryGcraRateLimiter
from prahari.adapters.features.memory import InMemoryFeatureStore
from prahari.application.admin_auth import IssueApiClientInput, issue_api_client
from prahari.client import SignedClient
from prahari.core.clock import MutableClock
from prahari.core.crypto import BlindIndexer
from prahari.domain.enums import IdentifierType, TenantKind
from prahari.main import create_app
from tests.conftest import make_test_settings
from tests.factories.auth_fakes import FakeAuthRepository, FakeIdempotencyStore, FakeNonceStore
from tests.factories.payments_fakes import InMemoryPaymentsRepository

pytestmark = pytest.mark.perf


async def test_scoring_p95_under_30ms_t_pay_13() -> None:
    """T-PAY-13: p95 server_latency_ms < 30 ms across 50 requests with InMemoryFeatureStore."""
    now = datetime(2026, 12, 4, 10, 0, tzinfo=UTC)
    clock = MutableClock(now)
    settings = make_test_settings(RATE_LIMIT_SCORE_PER_SEC=2000, RATE_LIMIT_DEFAULT_PER_SEC=2000)
    auth_repo = FakeAuthRepository()
    tenant_a = uuid4()
    auth_repo.register_tenant(tenant_a, "PRBA", TenantKind.BANK)
    cli_creds = await issue_api_client(
        repo=auth_repo,
        settings=settings,
        clock=clock,
        params=IssueApiClientInput(
            tenant_id=tenant_a,
            name="perf-orch",
            scopes=["payments:score"],
            allowed_ips=None,
            created_by=uuid4(),
        ),
    )

    pay_repo = InMemoryPaymentsRepository(cursor_signing_key=settings.cursor_signing_key_bytes)
    blind = BlindIndexer(settings.blind_index_key_bytes)
    pay_repo.seed_customer_account(
        tenant_id=tenant_a,
        external_ref="CIF-PERF-1",
        account_bidx=blind.digest(IdentifierType.ACCOUNT, "PRBA0000001:900000001"),
        meta={"birth_year": 1990, "preferred_language": "en"},
    )

    app = create_app(settings)
    app.state.clock = clock
    app.state.auth_repo = auth_repo
    app.state.nonce_store = FakeNonceStore()
    app.state.idempotency_store = FakeIdempotencyStore()
    app.state.rate_limiter = InMemoryGcraRateLimiter()
    app.state.feature_store = InMemoryFeatureStore()
    app.state.payments_repo = pay_repo

    latencies_ms: list[float] = []
    async with SignedClient(
        base_url="http://test",
        api_key=cli_creds.api_key,
        signing_secret=base64.b64decode(cli_creds.signing_secret_b64),
        clock=clock,
        transport=httpx.ASGITransport(app=app),
    ) as cli:
        for i in range(50):
            res = await cli.post(
                "/v1/payments/score",
                json_body={
                    "txn_ref": f"PERF-{i:04d}",
                    "rail": "UPI",
                    "initiated_at": now.isoformat(),
                    "payer": {"account_ref": "PRBA0000001:900000001", "customer_ref": "CIF-PERF-1"},
                    "payee": {"kind": "VPA", "vpa": f"friend{i}@prbb", "verified_merchant": False},
                    "amount_paise": 250_000,
                    "channel": "MOBILE_APP",
                    "session": {
                        "device_id": "dev-p1",
                        "new_device": False,
                        "on_active_call": False,
                        "screen_share_active": False,
                        "remote_access_app_present": False,
                    },
                },
            )
            assert res.status_code == 200
            latencies_ms.append(float(res.json()["server_latency_ms"]))

    latencies_ms.sort()
    p95 = latencies_ms[math.ceil(0.95 * len(latencies_ms)) - 1]
    assert p95 < 30.0, f"p95={p95:.2f}ms exceeded 30ms"
