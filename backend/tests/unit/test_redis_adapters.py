"""Unit and failure-mode tests for Redis adapters, Lua reload, revocation fail-closed, and pool reconnect."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest
from pydantic import SecretStr
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import NoScriptError

from prahari.adapters.auth.rate_limit import InMemoryGcraRateLimiter, RedisGcraRateLimiter
from prahari.adapters.auth.token_revocation import (
    InMemoryTokenRevocationStore,
    ResilientTokenRevocationStore,
)
from prahari.adapters.features.memory import InMemoryFeatureStore
from prahari.adapters.features.redis_client import RedisPoolManager, create_redis_client
from prahari.adapters.features.redis_store import RedisFeatureStore
from prahari.adapters.features.resilient import ResilientFeatureStore
from prahari.ports.feature_store import FeatureReadQuery, PaymentAttemptEvent, PaymentExecutedEvent
from tests.conftest import make_test_settings


class _StubRedis:
    """Minimal protocol stub simulating bytes SHA responses, NOSCRIPT, and outages."""

    def __init__(self) -> None:
        self.fail_next = False
        self.hang_next = False
        self.noscript_once = False
        self.kv: dict[str, bytes] = {}
        self.last_set_kwargs: dict[str, Any] = {}
        self.script_loads = 0
        self.evals: list[tuple[str, int, tuple[Any, ...]]] = []
        self.hdel_calls: list[tuple[str, tuple[str, ...]]] = []

    async def script_load(self, script: str) -> bytes:
        del script
        if self.fail_next:
            raise RedisConnectionError("simulated redis down")
        self.script_loads += 1
        return f"sha_{self.script_loads}".encode()

    async def evalsha(self, sha: str, numkeys: int, *keys_and_args: Any) -> Any:
        if self.hang_next:
            await asyncio.sleep(1.0)
        if self.fail_next:
            raise RedisConnectionError("simulated redis down")
        if self.noscript_once:
            self.noscript_once = False
            raise NoScriptError("NOSCRIPT")
        self.evals.append((sha, numkeys, keys_and_args))
        if sha.startswith("sha_") and numkeys == 1:
            # GCRA response: [allowed, remaining, reset, retry]
            return [1, 9, 1, 0]
        return b'{"out_count_1h": 1}'

    async def set(self, key: str, value: str, **kwargs: Any) -> bool:
        if self.fail_next:
            raise RedisConnectionError("simulated redis down")
        self.last_set_kwargs = {"key": key, "value": value, **kwargs}
        self.kv[key] = value.encode("utf-8")
        return True

    async def exists(self, key: str) -> int:
        if self.fail_next:
            raise RedisConnectionError("simulated redis down")
        return 1 if key in self.kv else 0

    async def get(self, key: str) -> bytes | None:
        if self.fail_next:
            raise RedisConnectionError("simulated redis down")
        return self.kv.get(key)

    async def hdel(self, key: str, *fields: str) -> int:
        self.hdel_calls.append((key, fields))
        return len(fields)

    async def aclose(self) -> None:
        return None


async def test_rate_limiter_decodes_bytes_sha_reloads_noscript_and_recovers() -> None:
    stub = _StubRedis()
    limiter = RedisGcraRateLimiter(stub, InMemoryGcraRateLimiter(), timeout_seconds=0.1)  # type: ignore[arg-type]

    d1 = await limiter.check(
        principal_key="p1",
        route_class="score",
        rate_per_sec=10,
        burst=10,
        now_seconds=1000.0,
    )
    assert d1.allowed is True
    assert d1.source == "redis"
    assert stub.evals[0][0] == "sha_1"

    # Simulate Redis script cache flush -> must reload once and still use Redis
    stub.noscript_once = True
    d2 = await limiter.check(
        principal_key="p1",
        route_class="score",
        rate_per_sec=10,
        burst=10,
        now_seconds=1000.1,
    )
    assert d2.source == "redis"
    assert stub.script_loads == 2

    # Simulate Redis outage -> degrades to memory_fallback, then recovers
    stub.fail_next = True
    d3 = await limiter.check(
        principal_key="p1",
        route_class="score",
        rate_per_sec=10,
        burst=10,
        now_seconds=1000.2,
    )
    assert d3.source == "memory_fallback"

    stub.fail_next = False
    d4 = await limiter.check(
        principal_key="p1",
        route_class="score",
        rate_per_sec=10,
        burst=10,
        now_seconds=1000.3,
    )
    assert d4.source == "redis"

    # Fail-closed distributed limiter denies when Redis is offline
    strict = RedisGcraRateLimiter(stub, InMemoryGcraRateLimiter(), fail_closed=True)  # type: ignore[arg-type]
    stub.fail_next = True
    d5 = await strict.check(
        principal_key="p1",
        route_class="score",
        rate_per_sec=10,
        burst=10,
        now_seconds=1000.4,
    )
    assert d5.allowed is False
    assert d5.source == "memory_fallback"


async def test_token_revocation_validation_exat_fallback_and_fail_closed() -> None:
    stub = _StubRedis()
    fallback = InMemoryTokenRevocationStore()
    store = ResilientTokenRevocationStore(stub, fallback, timeout_seconds=0.1)  # type: ignore[arg-type]

    # Invalid token identifiers rejected on write and fail-closed on read
    for bad_id in ("", "   ", "bad token", "bad\nid", "x" * 257):
        with pytest.raises(ValueError, match="Invalid token"):
            await store.revoke_token(bad_id, 2000.0)
        assert await store.is_token_revoked(bad_id, 1000.0) is True

    # Valid revocation uses EXAT (exp + 60) and survives duplicate revocation
    await store.revoke_token("jti:tok-1", 1500.0)
    assert stub.last_set_kwargs["exat"] == 1560
    await store.revoke_token("jti:tok-1", 1600.0)
    assert stub.last_set_kwargs["exat"] == 1660
    assert await store.is_token_revoked("jti:tok-1", 1200.0) is True
    assert await store.is_token_revoked("jti:missing", 1200.0) is False

    # Redis outage must still deny a revoked token via fallback
    stub.fail_next = True
    assert await store.is_token_revoked("jti:tok-1", 1200.0) is True
    # Revocation performed while Redis is offline persists to fallback and holds after Redis reconnects
    await store.revoke_token("jti:offline-tok", 1700.0)
    stub.fail_next = False
    assert await store.is_token_revoked("jti:offline-tok", 1200.0) is True

    # Expired revocation no longer blocks
    await store.revoke_token("jti:exp-tok", 1100.0)
    stub.kv.pop("revoked_tok:jti:exp-tok", None)
    assert await store.is_token_revoked("jti:exp-tok", 1200.0) is False

    # Dual outage (Redis + fallback error) fails closed
    class _BrokenFallback(InMemoryTokenRevocationStore):
        async def is_token_revoked(self, token_id: str, now_ts: float) -> bool:
            del token_id, now_ts
            raise RuntimeError("db unavailable")

        async def user_revoked_before(self, user_id: Any) -> float | None:
            del user_id
            raise RuntimeError("db unavailable")

    stub.fail_next = True
    fail_closed_store = ResilientTokenRevocationStore(stub, _BrokenFallback(), timeout_seconds=0.1)  # type: ignore[arg-type]
    assert await fail_closed_store.is_token_revoked("jti:any", 1200.0) is True
    assert await fail_closed_store.user_revoked_before(uuid4()) == float("inf")


async def test_redis_feature_store_lua_writes_timeout_and_pool_manager() -> None:
    stub = _StubRedis()
    rds = RedisFeatureStore(stub)  # type: ignore[arg-type]
    now = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
    tid, aid, did = uuid4(), uuid4(), uuid4()

    await rds.record_payment_attempt(
        PaymentAttemptEvent(
            tenant_id=tid,
            payer_account_id=aid,
            decision_id=did,
            amount_paise=50000,
            payee_bidx=b"\x01" * 32,
            at=now,
            is_new_payee=True,
        )
    )
    await rds.record_payment_executed(
        PaymentExecutedEvent(
            tenant_id=tid,
            payer_account_id=aid,
            amount_paise=50000,
            payee_bidx=b"\x01" * 32,
            at=now,
        )
    )
    assert len(stub.evals) == 2
    assert stub.evals[1][1] == 2  # welford + edges keys

    await rds.set_median_daily_30d(tenant_id=tid, payer_account_id=aid, median_paise=None)
    assert stub.hdel_calls == [(f"welford:{tid}:{aid}", ("median_daily_30d_paise",))]

    # ResilientFeatureStore bounds primary read & write timeouts
    class _SlowPrimary(InMemoryFeatureStore):
        async def record_payment_attempt(self, event: PaymentAttemptEvent) -> None:
            del event
            await asyncio.sleep(0.5)

        async def record_payment_executed(self, event: PaymentExecutedEvent) -> None:
            del event
            await asyncio.sleep(0.5)

        async def read_scoring_features(self, query: FeatureReadQuery) -> Any:
            del query
            await asyncio.sleep(0.5)

    resilient = ResilientFeatureStore(primary=_SlowPrimary(), fallback=InMemoryFeatureStore(), timeout_ms=20)
    res = await resilient.read_scoring_features(
        FeatureReadQuery(
            tenant_id=tid,
            payer_account_id=aid,
            payer_customer_id=uuid4(),
            payee_bidx=b"\x01" * 32,
            payee_net_id=None,
            now=now,
        )
    )
    assert res.degraded is True
    await resilient.record_payment_attempt(
        PaymentAttemptEvent(
            tenant_id=tid,
            payer_account_id=aid,
            decision_id=did,
            amount_paise=100,
            payee_bidx=b"\x01" * 32,
            at=now,
            is_new_payee=False,
        )
    )
    await resilient.record_payment_executed(
        PaymentExecutedEvent(
            tenant_id=tid,
            payer_account_id=aid,
            amount_paise=100,
            payee_bidx=b"\x01" * 32,
            at=now,
        )
    )

    # Client factory & pool manager
    cfg = make_test_settings(REDIS_URL=SecretStr("redis://127.0.0.1:6379/0"), FEATURE_STORE_TIMEOUT_MS=25)
    client = create_redis_client(cfg)
    assert client is not None
    await client.aclose()

    mgr = RedisPoolManager("redis://127.0.0.1:6379/0", socket_timeout_seconds=0.2)
    old_client = mgr.client
    new_client = await mgr.reconnect()
    assert new_client is not old_client
    await mgr.aclose()
