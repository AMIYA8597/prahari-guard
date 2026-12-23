"""run_idempotent frees the Idempotency-Key when the handler fails (P0 item 7)."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from starlette.requests import Request

from prahari.api.idempotency import run_idempotent
from prahari.core.clock import FrozenClock
from prahari.core.metrics import IDEMPOTENCY_STORE_ERRORS_TOTAL
from prahari.domain.authz import Principal
from prahari.domain.enums import TenantKind
from tests.factories.auth_fakes import FakeIdempotencyStore


def _request(store: FakeIdempotencyStore) -> Request:
    app = SimpleNamespace(
        state=SimpleNamespace(
            idempotency_store=store,
            clock=FrozenClock(datetime(2026, 12, 4, 12, 0, tzinfo=UTC)),
        )
    )
    scope: dict[str, Any] = {
        "type": "http",
        "method": "POST",
        "path": "/v1/complaints",
        "headers": [(b"idempotency-key", b"retry-key-0001")],
        "query_string": b"",
        "app": app,
    }
    return Request(scope)


def _principal() -> Principal:
    return Principal(
        kind="API_CLIENT",
        principal_id="api:c1",
        tenant_id=uuid4(),
        tenant_code="PRBA",
        tenant_kind=TenantKind.BANK,
        roles=frozenset(),
        permissions=frozenset(),
        display_name="client",
    )


async def test_failed_handler_releases_key_and_retry_succeeds() -> None:
    store = FakeIdempotencyStore()
    principal = _principal()
    calls = 0

    async def flaky() -> dict[str, Any]:
        nonlocal calls
        calls += 1
        if calls == 1:
            msg = "transient failure"
            raise RuntimeError(msg)
        return {"ok": True}

    with pytest.raises(RuntimeError):
        await run_idempotent(
            request=_request(store), principal=principal, body_dict={"a": 1}, status_code=201, handler=flaky
        )
    resp = await run_idempotent(
        request=_request(store), principal=principal, body_dict={"a": 1}, status_code=201, handler=flaky
    )
    assert resp.status_code == 201
    assert calls == 2
    replay = await run_idempotent(
        request=_request(store), principal=principal, body_dict={"a": 1}, status_code=201, handler=flaky
    )
    assert replay.headers["Idempotent-Replayed"] == "true"
    assert calls == 2


class _FlakyCompleteStore(FakeIdempotencyStore):
    """Fails `complete` a fixed number of times (or always) to simulate a DB blip after commit."""

    def __init__(self, failures: int) -> None:
        super().__init__()
        self.failures = failures
        self.complete_calls = 0

    async def complete(self, ref: Any, *, response_status: int, response_body: dict[str, Any]) -> None:
        self.complete_calls += 1
        if self.complete_calls <= self.failures:
            msg = "store unavailable"
            raise ConnectionError(msg)
        await super().complete(ref, response_status=response_status, response_body=response_body)


async def _ok() -> dict[str, Any]:
    return {"ok": True}


async def test_transient_complete_failure_is_retried_and_the_response_is_recorded() -> None:
    store = _FlakyCompleteStore(failures=2)
    principal = _principal()
    resp = await run_idempotent(
        request=_request(store), principal=principal, body_dict={}, status_code=201, handler=_ok
    )
    assert resp.status_code == 201
    assert store.complete_calls == 3
    replay = await run_idempotent(
        request=_request(store), principal=principal, body_dict={}, status_code=201, handler=_ok
    )
    assert replay.headers["Idempotent-Replayed"] == "true"


async def test_persistent_complete_failure_still_returns_the_committed_result() -> None:
    store = _FlakyCompleteStore(failures=99)
    before = IDEMPOTENCY_STORE_ERRORS_TOTAL.labels(operation="complete")._value.get()
    resp = await run_idempotent(
        request=_request(store), principal=_principal(), body_dict={}, status_code=201, handler=_ok
    )
    # The handler's transaction committed: a 500 here would invite a duplicate retry.
    assert resp.status_code == 201
    assert IDEMPOTENCY_STORE_ERRORS_TOTAL.labels(operation="complete")._value.get() == before + 1


class _BrokenReleaseStore(FakeIdempotencyStore):
    async def release(self, ref: Any, *, now: datetime) -> None:  # noqa: ARG002  # signature matches the port
        msg = "store unavailable"
        raise ConnectionError(msg)


async def test_failing_release_does_not_mask_the_handler_error() -> None:
    async def boom() -> dict[str, Any]:
        msg = "handler failed"
        raise ValueError(msg)

    with pytest.raises(ValueError, match="handler failed"):
        await run_idempotent(
            request=_request(_BrokenReleaseStore()),
            principal=_principal(),
            body_dict={},
            status_code=201,
            handler=boom,
        )
