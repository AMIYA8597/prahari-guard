"""Schemathesis OpenAPI contract smoke test verifying no unhandled 5xx across API routes."""

from __future__ import annotations

from datetime import UTC, datetime

import schemathesis
from hypothesis import HealthCheck
from hypothesis import settings as hyp_settings

from prahari.adapters.auth.rate_limit import InMemoryGcraRateLimiter
from prahari.adapters.features.memory import InMemoryFeatureStore
from prahari.api.security import JwksVerifier
from prahari.core.clock import MutableClock
from prahari.main import create_app
from tests.conftest import make_test_settings
from tests.factories.auth_fakes import FakeAuthRepository, FakeIdempotencyStore, FakeNonceStore


def _build_contract_app() -> AnyApp:
    settings = make_test_settings(ENV="demo", RATE_LIMIT_DEFAULT_PER_SEC=2000)
    clock = MutableClock(datetime(2026, 12, 4, 12, 0, tzinfo=UTC))
    app = create_app(settings)
    app.state.clock = clock
    app.state.auth_repo = FakeAuthRepository()
    app.state.nonce_store = FakeNonceStore()
    app.state.idempotency_store = FakeIdempotencyStore()
    app.state.rate_limiter = InMemoryGcraRateLimiter()
    app.state.feature_store = InMemoryFeatureStore()
    app.state.jwks_verifier = JwksVerifier(settings=settings, clock=clock)
    return app


AnyApp = object
_app = _build_contract_app()
schema = schemathesis.openapi.from_asgi("/openapi.json", app=_app)  # type: ignore[arg-type]


@hyp_settings(
    max_examples=2,
    suppress_health_check=[
        HealthCheck.too_slow,
        HealthCheck.filter_too_much,
        HealthCheck.function_scoped_fixture,
    ],
    deadline=None,
)
@schema.exclude(path="/health/ready").parametrize()
def test_openapi_no_server_errors(case: schemathesis.Case) -> None:
    """Assert generated inputs across /v1/* routes never trigger 5xx server errors."""
    response = case.call()
    assert response.status_code < 500
