"""Live Postgres & Redis integration tests for Phase B5 (T-FEAT-03, T-FEAT-05)."""

from __future__ import annotations

import json
import os
import random
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from prahari.adapters.db.uow import tenant_tx
from prahari.adapters.features.memory import InMemoryFeatureStore
from prahari.adapters.features.postgres_store import PostgresFeatureStore
from prahari.adapters.features.redis_store import RedisFeatureStore
from prahari.domain.features import FEATURE_SCHEMA_FIELDS
from prahari.ports.feature_store import FeatureReadQuery, PaymentAttemptEvent


def _resolve_redis_url() -> str | None:
    url = os.environ.get("TEST_REDIS_URL") or os.environ.get("REDIS_URL")
    if not url and os.environ.get("PRAHARI_REQUIRE_LIVE_REDIS") == "1":
        pytest.fail("PRAHARI_REQUIRE_LIVE_REDIS=1 but neither TEST_REDIS_URL nor REDIS_URL is set")
    return url


@pytest.mark.integration
@pytest.mark.redis
async def test_t_feat_03_differential_memory_postgres_redis() -> None:
    """T-FEAT-03: Memory, Redis Lua, and Postgres produce identical 1h/24h/7d features on random streams."""
    db_url = os.environ.get("TEST_DATABASE_URL")
    api_url = os.environ.get("DATABASE_URL") or ""
    redis_url = _resolve_redis_url()
    if not db_url or "prahari_api" not in api_url:
        pytest.skip("TEST_DATABASE_URL and DATABASE_URL (prahari_api) required for differential test")
    if not redis_url:  # PRAHARI_REQUIRE_LIVE_REDIS already fails inside _resolve_redis_url
        pytest.skip("REDIS_URL or TEST_REDIS_URL required for differential test")

    engine = create_async_engine(db_url)  # superuser: seeds rows only
    api_engine = create_async_engine(api_url)  # the store runs as the role live scoring uses
    redis = Redis.from_url(redis_url)
    mem = InMemoryFeatureStore()
    pg = PostgresFeatureStore(api_engine)
    rds = RedisFeatureStore(redis)

    tenant_id = uuid4()
    cust_id = uuid4()
    payer_id = uuid4()
    now = datetime(2026, 12, 4, 15, 0, tzinfo=UTC)
    rng = random.Random(42)  # noqa: S311  # nosec B311 - deterministic test stream
    payees = [bytes([i + 1]) * 32 for i in range(5)]

    try:
        async with tenant_tx(engine, tenant_id) as conn:
            await conn.execute(
                text(
                    "INSERT INTO prahari.tenants(id, code, name, kind, bank_code, created_at) "
                    "VALUES (:id, :code, 'DiffBank', 'BANK', NULL, :now)"
                ),
                {"id": tenant_id, "code": f"DIFF_{tenant_id.hex[:8].upper()}", "now": now},
            )
            await conn.execute(
                text(
                    "INSERT INTO prahari.customers(id, tenant_id, external_ref, customer_type, "
                    "full_name_enc, is_person_with_disability, preferred_language, kyc_risk_category, "
                    "kill_switch_on, created_at, updated_at) "
                    "VALUES (:cid, :tid, 'C1', 'INDIVIDUAL', '\\x00', false, 'en', 'LOW', false, :now, :now)"
                ),
                {"cid": cust_id, "tid": tenant_id, "now": now},
            )
            await conn.execute(
                text(
                    "INSERT INTO prahari.accounts(id, tenant_id, customer_id, account_number_enc, "
                    "account_bidx, ifsc, account_type, status, opened_at, declared_profile, "
                    "balance_paise, created_at, updated_at) "
                    "VALUES (:aid, :tid, :cid, '\\x00', :abidx, 'PRBD0000001', 'INDIVIDUAL', 'ACTIVE', "
                    ":opened, CAST(:prof AS jsonb), 10000000, :now, :now)"
                ),
                {
                    "aid": payer_id,
                    "tid": tenant_id,
                    "cid": cust_id,
                    "abidx": b"\x99" * 32,
                    "opened": now - timedelta(days=90),
                    "prof": '{"expected_monthly_credit_paise":100000,"occupation":"SELF"}',
                    "now": now,
                },
            )

        seen_payees: set[bytes] = set()
        for step in range(25):
            at = now - timedelta(minutes=rng.randint(1, 7 * 24 * 60 - 120))
            amt = rng.randint(50_000, 1_500_000)
            pbidx = rng.choice(payees)
            dec_id = uuid4()
            is_new = pbidx not in seen_payees
            seen_payees.add(pbidx)

            attempt = PaymentAttemptEvent(
                tenant_id=tenant_id,
                payer_account_id=payer_id,
                decision_id=dec_id,
                amount_paise=amt,
                payee_bidx=pbidx,
                at=at,
                is_new_payee=is_new,
            )
            await mem.record_payment_attempt(attempt)
            await rds.record_payment_attempt(attempt)
            async with tenant_tx(engine, tenant_id) as conn:
                await conn.execute(
                    text(
                        "INSERT INTO prahari.payment_decisions("
                        "id, tenant_id, created_at, txn_ref, payer_account_id, payer_customer_id, "
                        "payee_bidx, amount_paise, rail, action, obligations, reason_codes, "
                        "payer_score, payer_model, policy_version, policy_hash, "
                        "feature_schema_version, feature_snapshot, degraded, server_latency_ms, "
                        "state, state_changed_at, version) "
                        "VALUES (:id, :tid, :at, :ref, :aid, :cid, :pbidx, :amt, 'UPI', 'ALLOW', "
                        "'{}', '{}', 0.1, 'baseline', '1', 'h', 'fs-1', '{}'::jsonb, false, 1.0, "
                        "'APPROVED', :at, 1)"
                    ),
                    {
                        "id": dec_id,
                        "tid": tenant_id,
                        "at": at,
                        "ref": f"ref-{step}",
                        "aid": payer_id,
                        "cid": cust_id,
                        "pbidx": pbidx,
                        "amt": amt,
                    },
                )
                if is_new:
                    await conn.execute(
                        text(
                            "INSERT INTO prahari.payee_edges(tenant_id, payer_account_id, payee_bidx, "
                            "first_seen_at, payment_count, total_paise) "
                            "VALUES (:tid, :aid, :pbidx, :at, 0, 0) ON CONFLICT DO NOTHING"
                        ),
                        {"tid": tenant_id, "aid": payer_id, "pbidx": pbidx, "at": at},
                    )

        query = FeatureReadQuery(
            tenant_id=tenant_id,
            payer_account_id=payer_id,
            payer_customer_id=cust_id,
            payee_bidx=payees[0],
            payee_net_id=None,
            now=now,
        )
        r_mem = await mem.read_scoring_features(query)
        r_pg = await pg.read_scoring_features(query)
        r_rds = await rds.read_scoring_features(query)

        for field in (
            "out_count_1h",
            "out_sum_1h_paise",
            "out_count_24h",
            "out_sum_24h_paise",
            "out_count_7d",
            "out_sum_7d_paise",
            "new_payees_7d",
        ):
            assert getattr(r_mem.features, field) == getattr(r_pg.features, field)
            assert getattr(r_mem.features, field) == getattr(r_rds.features, field)
    finally:
        await redis.aclose()
        await engine.dispose()
        await api_engine.dispose()


@pytest.mark.redis
async def test_t_feat_05_live_redis_lua_full_schema_nulls() -> None:
    """T-FEAT-05: Execute actual features_v1.lua on Redis and verify all fs-1 keys + nulls."""
    redis_url = _resolve_redis_url()
    if not redis_url:
        pytest.skip("REDIS_URL or TEST_REDIS_URL required for live Redis Lua test")
    redis = Redis.from_url(redis_url)
    store = RedisFeatureStore(redis)
    try:
        res = await store.read_scoring_features(
            FeatureReadQuery(
                tenant_id=uuid4(),
                payer_account_id=uuid4(),
                payer_customer_id=uuid4(),
                payee_bidx=b"\x02" * 32,
                payee_net_id=None,
                now=datetime(2026, 12, 4, 15, 0, tzinfo=UTC),
            )
        )
        raw_dict = json.loads(json.dumps(res.features.to_dict()))
        assert set(raw_dict.keys()) == set(FEATURE_SCHEMA_FIELDS)
        assert raw_dict["payee_local_mule_score"] is None
        assert raw_dict["payee_consortium_level"] is None
    finally:
        await redis.aclose()
