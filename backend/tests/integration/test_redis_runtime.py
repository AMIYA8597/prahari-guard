"""Live Redis integration tests covering Lua scripts, JWT revocation, rate limiting, and reconnection."""

from __future__ import annotations

import asyncio
import math
import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import create_async_engine

from prahari.adapters.auth.rate_limit import InMemoryGcraRateLimiter, RedisGcraRateLimiter
from prahari.adapters.auth.token_revocation import (
    InMemoryTokenRevocationStore,
    ResilientTokenRevocationStore,
)
from prahari.adapters.db.repositories.auth_repo import PostgresTokenRevocationStore
from prahari.adapters.features.redis_client import RedisPoolManager, build_redis_client
from prahari.adapters.features.redis_store import RedisFeatureStore
from prahari.ports.feature_store import FeatureReadQuery, PaymentAttemptEvent, PaymentExecutedEvent


def _require_redis_url() -> str:
    url = os.environ.get("TEST_REDIS_URL") or os.environ.get("REDIS_URL")
    if not url:
        if os.environ.get("PRAHARI_REQUIRE_LIVE_REDIS") == "1":
            pytest.fail("PRAHARI_REQUIRE_LIVE_REDIS=1 but neither TEST_REDIS_URL nor REDIS_URL is set")
        pytest.skip("REDIS_URL or TEST_REDIS_URL required for live Redis integration tests")
    return url


@pytest.mark.redis
async def test_live_redis_feature_store_executed_lua_and_noscript_recovery() -> None:
    """Verify atomic Welford/edge Lua writes, SCRIPT FLUSH NOSCRIPT reload, caches, and tenant isolation."""
    url = _require_redis_url()
    redis = build_redis_client(url, socket_timeout_seconds=1.0)
    store = RedisFeatureStore(redis)
    t1, t2 = uuid4(), uuid4()
    payer, cust = uuid4(), uuid4()
    payee = b"\xab" * 32
    net_id = b"\xcd" * 32
    now = datetime(2026, 12, 5, 14, 0, tzinfo=UTC)

    try:
        # Concurrent record_payment_executed updates must not lose Welford or edge counts
        await asyncio.gather(
            *[
                store.record_payment_executed(
                    PaymentExecutedEvent(
                        tenant_id=t1,
                        payer_account_id=payer,
                        amount_paise=10_000 * (i + 1),
                        payee_bidx=payee,
                        at=now - timedelta(minutes=i),
                    )
                )
                for i in range(6)
            ]
        )
        await store.record_payment_attempt(
            PaymentAttemptEvent(
                tenant_id=t1,
                payer_account_id=payer,
                decision_id=uuid4(),
                amount_paise=25_000,
                payee_bidx=payee,
                at=now - timedelta(minutes=5),
                is_new_payee=True,
            )
        )
        await store.set_liquidity_last(
            tenant_id=t1, payer_account_id=payer, occurred_at=now - timedelta(hours=2)
        )
        await store.set_median_daily_30d(tenant_id=t1, payer_account_id=payer, median_paise=150_000)
        await store.set_mule_cache(
            tenant_id=t1,
            identifier_bidx=payee,
            payload={
                "score": 0.77,
                "opened_at_ms": int((now - timedelta(days=12)).timestamp() * 1000),
                "account_type_class": "INDIVIDUAL",
                "verified_merchant": False,
            },
        )
        await store.set_consortium_cache(net_id=net_id, risk_level="SUSPECT")
        await store.set_mobile_risk_cache(
            net_id=net_id,
            level="HIGH",
            expires_at=now + timedelta(days=1),
            revoked=True,
        )

        # Flush Redis script cache to exercise real NoScriptError reload
        await redis.script_flush()

        res_t1 = await store.read_scoring_features(
            FeatureReadQuery(
                tenant_id=t1,
                payer_account_id=payer,
                payer_customer_id=cust,
                payee_bidx=payee,
                payee_net_id=net_id,
                now=now,
            )
        )
        assert res_t1.features.payer_amount_stats_n == 6
        assert res_t1.features.payee_payment_count == 6
        assert res_t1.features.payee_total_paise == 210_000
        assert res_t1.features.first_time_payee is False
        assert res_t1.features.liquidity_event_72h is True
        assert res_t1.features.payer_median_daily_outflow_30d_paise == 150_000
        assert res_t1.features.payee_local_mule_score == pytest.approx(0.77)
        assert res_t1.features.payee_account_age_days == 12
        assert res_t1.features.payee_consortium_level == "SUSPECT"
        assert res_t1.features.payee_mobile_risk_level == "HIGH"
        assert res_t1.features.payee_revoked_mobile is True
        expected_mean = sum(math.log1p((10_000 * (i + 1)) / 100.0) for i in range(6)) / 6.0
        assert res_t1.features.payer_amount_mean_log == pytest.approx(expected_mean, rel=1e-6)

        # Tenant isolation: t2 must see zero payer/mule state
        res_t2 = await store.read_scoring_features(
            FeatureReadQuery(
                tenant_id=t2,
                payer_account_id=payer,
                payer_customer_id=cust,
                payee_bidx=payee,
                payee_net_id=None,
                now=now,
            )
        )
        assert res_t2.features.payer_amount_stats_n == 0
        assert res_t2.features.payee_payment_count == 0
        assert res_t2.features.payee_local_mule_score is None
    finally:
        await redis.aclose()


@pytest.mark.redis
async def test_live_redis_distributed_rate_limiter() -> None:
    """Verify atomic GCRA across two independent Redis-backed limiter instances and window recovery."""
    url = _require_redis_url()
    r1 = build_redis_client(url, socket_timeout_seconds=1.0)
    r2 = build_redis_client(url, socket_timeout_seconds=1.0)
    lim1 = RedisGcraRateLimiter(r1, InMemoryGcraRateLimiter(), timeout_seconds=1.0)
    lim2 = RedisGcraRateLimiter(r2, InMemoryGcraRateLimiter(), timeout_seconds=1.0)
    principal = f"live-rl-{uuid4()}"
    t0 = 1_796_480_000.0

    try:
        # Burst=5, rate=5/sec -> concurrent calls across 2 workers allow exactly 5 and deny rest
        results = await asyncio.gather(
            *[
                (lim1 if i % 2 == 0 else lim2).check(
                    principal_key=principal,
                    route_class="score",
                    rate_per_sec=5,
                    burst=5,
                    now_seconds=t0,
                )
                for i in range(8)
            ]
        )
        assert all(d.source == "redis" for d in results)
        assert sum(1 for d in results if d.allowed) == 5
        assert sum(1 for d in results if not d.allowed) == 3

        # After 1.2s (> 1/5s), capacity recovers
        recovered = await lim1.check(
            principal_key=principal,
            route_class="score",
            rate_per_sec=5,
            burst=5,
            now_seconds=t0 + 1.2,
        )
        assert recovered.allowed is True
        assert recovered.source == "redis"
    finally:
        await r1.aclose()
        await r2.aclose()


@pytest.mark.integration
@pytest.mark.redis
async def test_live_redis_jwt_revocation_and_postgres_fallback() -> None:
    """Verify Redis + Postgres token revocation parity, TTL expiration, and outage resilience."""
    url = _require_redis_url()
    db_url = os.environ.get("TEST_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if not db_url:
        pytest.skip("TEST_DATABASE_URL required for Postgres token revocation fallback test")

    redis = Redis.from_url(url, decode_responses=False)
    engine = create_async_engine(db_url)
    pg_store = PostgresTokenRevocationStore(engine)
    store = ResilientTokenRevocationStore(redis, pg_store, timeout_seconds=1.0)

    now_ts = datetime(2026, 12, 5, 14, 0, tzinfo=UTC).timestamp()
    tok_id = f"jti:{uuid4()}"
    exp_tok = f"jti:{uuid4()}"
    uid = uuid4()

    try:
        assert await store.is_token_revoked(tok_id, now_ts) is False
        await store.revoke_token(tok_id, now_ts + 600)
        await store.revoke_token(tok_id, now_ts + 900)  # duplicate extends expiry cleanly
        assert await store.is_token_revoked(tok_id, now_ts) is True

        # Even if Redis key is deleted/evicted, Postgres fallback preserves revocation
        await redis.delete(f"revoked_tok:{tok_id}")
        assert await store.is_token_revoked(tok_id, now_ts) is True

        # Expired token is no longer considered revoked
        await store.revoke_token(exp_tok, now_ts - 120)
        assert await store.is_token_revoked(exp_tok, now_ts) is False

        await store.revoke_user_sessions(uid, now_ts)
        before = await store.user_revoked_before(uid)
        assert before is not None
        assert before == pytest.approx(now_ts, abs=1.0)
    finally:
        await redis.aclose()
        await engine.dispose()


@pytest.mark.redis
async def test_live_redis_pool_manager_reconnect() -> None:
    """Verify RedisPoolManager connects, recreates pool cleanly on reconnect(), and stays healthy."""
    url = _require_redis_url()
    mgr = RedisPoolManager(url, socket_timeout_seconds=1.0, connect_timeout_seconds=1.0)
    try:
        assert await mgr.client.ping() is True
        reconnected = await mgr.reconnect()
        assert await reconnected.ping() is True
        store = ResilientTokenRevocationStore(reconnected, InMemoryTokenRevocationStore())
        tok = f"jti:{uuid4()}"
        await store.revoke_token(tok, datetime(2027, 1, 1, tzinfo=UTC).timestamp())
        assert await store.is_token_revoked(tok, datetime(2026, 12, 5, tzinfo=UTC).timestamp()) is True
    finally:
        await mgr.aclose()
