"""Unit tests for Phase B5 feature streaming, schema freshness, Lua contract, and resilience."""

from __future__ import annotations

import asyncio
import json
import math
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from redis.exceptions import NoScriptError

from prahari.adapters.features.memory import InMemoryFeatureStore
from prahari.adapters.features.postgres_store import PostgresFeatureStore
from prahari.adapters.features.redis_store import RedisFeatureStore
from prahari.adapters.features.resilient import ResilientFeatureStore
from prahari.domain.features import (
    FEATURE_SCHEMA_FIELDS,
    FEATURE_SCHEMA_VERSION,
    FeatureSchemaFs1,
    VelocityAttempt,
    Welford,
    amount_z,
    compute_velocity_window,
)
from prahari.ports.feature_store import (
    AccountRegistration,
    FeatureReadQuery,
    PaymentAttemptEvent,
    PaymentExecutedEvent,
    TransactionFeatureEvent,
)

_LUA_FILE = (
    Path(__file__).resolve().parents[2]
    / "src"
    / "prahari"
    / "adapters"
    / "features"
    / "lua"
    / "features_v1.lua"
)
_SCHEMA_DOC = Path(__file__).resolve().parents[3] / "docs" / "feature-schema.md"


def test_feature_schema_doc_is_fresh() -> None:
    """Assert `docs/feature-schema.md` stays aligned with `FeatureSchemaFs1`."""
    content = _SCHEMA_DOC.read_text(encoding="utf-8")
    assert FEATURE_SCHEMA_VERSION in content
    for field_name in FEATURE_SCHEMA_FIELDS:
        assert f"`{field_name}`" in content, f"Missing {field_name} in docs/feature-schema.md"


def test_t_feat_01_window_maths_at_boundaries() -> None:
    """T-FEAT-01: Closed boundaries at 1h, 24h, and 168-hour 7d window edges."""
    now = datetime(2026, 12, 4, 12, 30, 0, tzinfo=UTC)
    now_ms = int(now.timestamp() * 1000)

    attempts = [
        VelocityAttempt(
            at_ms=now_ms - 3_600_000, decision_id="a1", amount_paise=100_000, payee_bidx_hex="p1"
        ),
        VelocityAttempt(
            at_ms=now_ms - 3_600_001, decision_id="a2", amount_paise=200_000, payee_bidx_hex="p2"
        ),
        VelocityAttempt(
            at_ms=now_ms - 86_400_000, decision_id="a3", amount_paise=300_000, payee_bidx_hex="p1"
        ),
        VelocityAttempt(
            at_ms=now_ms - 86_400_001, decision_id="a4", amount_paise=400_000, payee_bidx_hex="p3"
        ),
        VelocityAttempt(
            at_ms=now_ms - 167 * 3_600_000, decision_id="a5", amount_paise=500_000, payee_bidx_hex="p4"
        ),
        VelocityAttempt(
            at_ms=now_ms - 168 * 3_600_000 - 1,
            decision_id="a6",
            amount_paise=999_000,
            payee_bidx_hex="p5",
        ),
        VelocityAttempt(at_ms=now_ms + 1, decision_id="a7", amount_paise=888_000, payee_bidx_hex="p6"),
    ]

    summary = compute_velocity_window(attempts, now_ms=now_ms)
    assert summary.out_count_1h == 1
    assert summary.out_sum_1h_paise == 100_000
    assert summary.out_count_24h == 3
    assert summary.out_sum_24h_paise == 600_000
    assert summary.out_count_7d == 5
    assert summary.out_sum_7d_paise == 1_500_000
    assert summary.new_payees_7d == 4


def test_welford_and_amount_z_thresholds() -> None:
    """Verify minimum sample count (n >= 5) and zero-variance guard in `amount_z`."""
    w = Welford()
    for _ in range(4):
        w = w.push(5.0)
    assert amount_z(w, 1_000_000) is None

    w_const = w.push(5.0)
    assert amount_z(w_const, 1_000_000) is None

    w_varied = Welford()
    for val in (10_000, 12_000, 15_000, 18_000, 20_000):
        w_varied = w_varied.push(math.log1p(val / 100.0))
    z = amount_z(w_varied, 5_000_000)
    assert z is not None
    assert z > 3.0


def test_t_feat_05_lua_script_contains_every_schema_field_and_null_handling() -> None:
    """T-FEAT-05: Assert features_v1.lua populates all 23 fs-1 keys and returns JSON nulls."""
    lua_src = _LUA_FILE.read_text(encoding="utf-8")
    assert "cjson.null" in lua_src
    assert "cjson.encode(result)" in lua_src
    for field_name in FEATURE_SCHEMA_FIELDS:
        assert f"{field_name} =" in lua_src, f"{field_name} missing in features_v1.lua"


def _trim_buckets(h: dict[str, str], min_bucket: int) -> None:
    for f in [f for f in h if int(f.split(":", 1)[1]) < min_bucket]:
        del h[f]


def _evict_oldest_edge(eh: dict[str, str], *, keep: str) -> None:
    oldest = min((f for f in eh if f != keep), key=lambda f: json.loads(eh[f])["last_paid_ms"])
    del eh[oldest]


class _FakeRedisClient:
    """Minimal async Redis stub testing EVALSHA, NOSCRIPT reload, HLL, and hash operations."""

    def __init__(self, *, raise_noscript_once: bool = True) -> None:
        self.raise_noscript_once = raise_noscript_once
        self.script_loads = 0
        self.evalsha_calls = 0
        self.hashes: dict[str, dict[str, str]] = {}
        self.zsets: dict[str, list[tuple[float, str]]] = {}
        self.hlls: dict[str, set[str]] = {}

    async def script_load(self, _script: str) -> str:
        self.script_loads += 1
        return f"sha_{self.script_loads}"

    def _eval_attempt(self, keys: tuple[str, ...], args: tuple[str, ...]) -> bytes:
        z_key, h_key = keys
        at_ms, member, cutoff_str, bucket, amt_str, is_new, min_bucket = args
        cutoff = float(cutoff_str)
        self.zsets.setdefault(z_key, []).append((float(at_ms), member))
        self.zsets[z_key] = [(s, m) for s, m in self.zsets[z_key] if s > cutoff]
        h = self.hashes.setdefault(h_key, {})
        if f"c:{bucket}" not in h:  # mirrors the Lua trim on the first write of a new bucket
            _trim_buckets(h, int(min_bucket))
        h[f"c:{bucket}"] = str(int(h.get(f"c:{bucket}", "0")) + 1)
        h[f"s:{bucket}"] = str(int(h.get(f"s:{bucket}", "0")) + int(amt_str))
        if is_new == "1":
            h[f"np:{bucket}"] = str(int(h.get(f"np:{bucket}", "0")) + 1)
        return b"1"

    async def evalsha(self, _sha: str, numkeys: int, *keys_and_args: str) -> bytes:
        self.evalsha_calls += 1
        if self.raise_noscript_once:
            self.raise_noscript_once = False
            raise NoScriptError("NOSCRIPT No matching script.")

        keys = keys_and_args[:numkeys]
        args = keys_and_args[numkeys:]
        if len(keys) == 2 and keys[0].startswith("vel:"):
            return self._eval_attempt(keys, args)

        if len(keys) == 2 and keys[0].startswith("welford:"):
            welford_key, edges_key = keys
            x_str, payee_hex, amt_str, at_ms, max_edges = args
            x = float(x_str)
            wh = self.hashes.setdefault(welford_key, {})
            n = int(wh.get("n", "0")) + 1
            mean = float(wh.get("mean", "0"))
            m2 = float(wh.get("m2", "0"))
            delta = x - mean
            mean += delta / n
            m2 += delta * (x - mean)
            wh["n"] = str(n)
            wh["mean"] = repr(mean)
            wh["m2"] = repr(m2)
            eh = self.hashes.setdefault(edges_key, {})
            raw_edge = eh.get(payee_hex)
            edge = json.loads(raw_edge) if raw_edge else {"payment_count": 0, "total_paise": 0}
            edge["payment_count"] = int(edge.get("payment_count", 0)) + 1
            edge["total_paise"] = int(edge.get("total_paise", 0)) + int(amt_str)
            edge["last_paid_ms"] = int(at_ms)
            eh[payee_hex] = json.dumps(edge)
            if len(eh) > int(max_edges):  # mirrors the Lua least-recently-paid eviction
                _evict_oldest_edge(eh, keep=payee_hex)
            return b"1"

        now_ms = int(args[0])
        cutoff_1h = now_ms - 3_600_000
        cutoff_24h = now_ms - 86_400_000
        vel_items = [
            VelocityAttempt(
                at_ms=int(score),
                decision_id=member.split(":", 1)[0],
                amount_paise=int(member.split(":", 1)[1]),
                payee_bidx_hex=args[1],
            )
            for score, member in self.zsets.get(keys[0], [])
            if cutoff_24h <= score <= now_ms
        ]
        c1 = sum(1 for item in vel_items if item.at_ms >= cutoff_1h)
        s1 = sum(item.amount_paise for item in vel_items if item.at_ms >= cutoff_1h)
        c24 = len(vel_items)
        s24 = sum(item.amount_paise for item in vel_items)

        wh = self.hashes.get(keys[2], {})
        empty = FeatureSchemaFs1(
            out_count_1h=c1,
            out_sum_1h_paise=s1,
            out_count_24h=c24,
            out_sum_24h_paise=s24,
            out_count_7d=c24,
            out_sum_7d_paise=s24,
            new_payees_7d=0,
            payer_amount_stats_n=int(wh["n"]) if "n" in wh else 0,
            payer_amount_mean_log=float(wh["mean"]) if "mean" in wh else 0.0,
            payer_amount_m2_log=float(wh["m2"]) if "m2" in wh else 0.0,
            first_time_payee=True,
            payee_payment_count=0,
            payee_total_paise=0,
            payee_whitelisted_effective=False,
            liquidity_event_72h=False,
            payee_revoked_mobile=False,
            payee_account_type_class="UNKNOWN",
            payee_verified_merchant=False,
        )
        return json.dumps(empty.to_dict()).encode("utf-8")

    async def hgetall(self, key: str) -> dict[bytes, bytes]:
        return {k.encode(): v.encode() for k, v in self.hashes.get(key, {}).items()}

    async def hget(self, key: str, field: str) -> bytes | None:
        val = self.hashes.get(key, {}).get(field)
        return val.encode() if val is not None else None

    async def hset(
        self,
        key: str,
        field: str | None = None,
        value: str | None = None,
        mapping: dict[str, str] | None = None,
    ) -> int:
        bucket = self.hashes.setdefault(key, {})
        if mapping:
            bucket.update(mapping)
            return len(mapping)
        if field is not None and value is not None:
            bucket[field] = value
            return 1
        return 0

    async def pfadd(self, key: str, *elements: str) -> int:
        self.hlls.setdefault(key, set()).update(elements)
        return 1

    async def pfcount(self, *keys: str) -> int:
        union: set[str] = set()
        for k in keys:
            union.update(self.hlls.get(k, set()))
        return len(union)

    async def expire(self, _key: str, _seconds: int) -> bool:
        return True


async def test_redis_store_noscript_reload_and_resilient_fallback() -> None:
    """Verify EVALSHA NOSCRIPT automatic reload and ResilientFeatureStore timeout degradation."""
    fake_redis: Any = _FakeRedisClient(raise_noscript_once=True)
    redis_store = RedisFeatureStore(fake_redis)

    tenant_id = uuid4()
    payer_id = uuid4()
    cust_id = uuid4()
    payee_bidx = b"\x01" * 32
    now = datetime(2026, 12, 4, 15, 0, tzinfo=UTC)
    query = FeatureReadQuery(
        tenant_id=tenant_id,
        payer_account_id=payer_id,
        payer_customer_id=cust_id,
        payee_bidx=payee_bidx,
        payee_net_id=None,
        now=now,
    )

    res = await redis_store.read_scoring_features(query)
    assert fake_redis.script_loads == 2
    assert res.source == "redis"
    assert res.degraded is False
    assert set(res.features.to_dict().keys()) == set(FEATURE_SCHEMA_FIELDS)

    await redis_store.pfadd_distinct_payer(
        tenant_id=tenant_id,
        account_id=payer_id,
        payer_net_id=b"\xaa" * 32,
        occurred_at=now,
    )
    mule_vec = await redis_store.compute_mule_features(tenant_id=tenant_id, account_id=payer_id, now=now)
    assert mule_vec.distinct_payers_24h == 1

    class _SlowPrimary(InMemoryFeatureStore):
        async def read_scoring_features(self, q: FeatureReadQuery) -> Any:
            await asyncio.sleep(0.05)
            return await super().read_scoring_features(q)

    mem_fallback = InMemoryFeatureStore()
    await mem_fallback.record_payment_attempt(
        PaymentAttemptEvent(
            tenant_id=tenant_id,
            payer_account_id=payer_id,
            decision_id=uuid4(),
            amount_paise=250_000,
            payee_bidx=payee_bidx,
            at=now - timedelta(minutes=10),
            is_new_payee=True,
        )
    )
    resilient = ResilientFeatureStore(primary=_SlowPrimary(), fallback=mem_fallback, timeout_ms=5)
    fb_res = await resilient.read_scoring_features(query)
    assert fb_res.degraded is True
    assert fb_res.source == "memory"
    assert fb_res.features.out_count_1h == 1
    assert fb_res.features.out_sum_1h_paise == 250_000

    class _FailingStore(InMemoryFeatureStore):
        async def read_scoring_features(self, q: FeatureReadQuery) -> Any:
            _ = q
            raise RuntimeError("boom")

    totally_down = ResilientFeatureStore(primary=_FailingStore(), fallback=_FailingStore(), timeout_ms=10)
    down_res = await totally_down.read_scoring_features(query)
    assert down_res.degraded is True
    assert down_res.source == "degraded"


async def test_inmemory_mule_features_end_to_end() -> None:
    """Exercise InMemoryFeatureStore mule feature aggregation (fan-in, dwell, declared ratio)."""
    mem = InMemoryFeatureStore()
    t_id = uuid4()
    acct_id = uuid4()
    bidx = b"\x11" * 32
    now = datetime(2026, 12, 4, 14, 0, tzinfo=UTC)

    mem.register_account(
        AccountRegistration(
            tenant_id=t_id,
            account_id=acct_id,
            account_bidx=bidx,
            opened_at=now - timedelta(days=120),
            expected_monthly_credit_paise=1_000_000,
        )
    )
    for i in range(3):
        mem.record_transaction(
            TransactionFeatureEvent(
                tenant_id=t_id,
                account_id=acct_id,
                occurred_at=now - timedelta(minutes=50 - i * 5),
                direction="CREDIT",
                amount_paise=1_000_000,
                counterparty_net_id=bytes([i + 1]) * 32,
                counterparty_bank_code=f"PRB{chr(65 + i)}",
                device_changed_before=(i == 0),
            )
        )
    mem.record_transaction(
        TransactionFeatureEvent(
            tenant_id=t_id,
            account_id=acct_id,
            occurred_at=now - timedelta(minutes=10),
            direction="DEBIT",
            amount_paise=2_500_000,
        )
    )

    vec = await mem.compute_mule_features(tenant_id=t_id, account_id=acct_id, now=now)
    assert vec.account_age_days == 120
    assert vec.credits_24h_count == 3
    assert vec.credits_24h_paise == 3_000_000
    assert vec.distinct_payers_24h == 3
    assert vec.distinct_payer_banks_24h == 3
    assert vec.declared_ratio_30d == pytest.approx(3.0)
    assert vec.pass_through_ratio_1h == pytest.approx(2_500_000 / 3_000_000)
    assert vec.median_dwell_minutes is not None
    assert vec.dormant_reactivated is True
    assert vec.new_device_before_burst is True


async def test_inmemory_scoring_features_and_cache_paths() -> None:
    """Exercise every scoring feature path in InMemoryFeatureStore."""
    mem = InMemoryFeatureStore()
    tenant_id = uuid4()
    payer_id = uuid4()
    cust_id = uuid4()
    payee_acct_id = uuid4()
    payee_bidx = b"\x22" * 32
    payee_net_id = b"\x33" * 32
    vpa_bidx = b"\x44" * 32
    now = datetime(2026, 12, 4, 15, 0, tzinfo=UTC)

    mem.register_account(
        AccountRegistration(
            tenant_id=tenant_id,
            account_id=payee_acct_id,
            account_bidx=payee_bidx,
            opened_at=now - timedelta(days=10),
            account_type_class="CORPORATE",
            verified_merchant=True,
            vpa_bidxes=(vpa_bidx,),
        )
    )
    mem.record_liquidity_event(
        tenant_id=tenant_id,
        customer_id=cust_id,
        occurred_at=now - timedelta(hours=12),
    )
    mem.set_whitelist(
        tenant_id=tenant_id,
        payer_account_id=payer_id,
        payee_bidx=payee_bidx,
        effective_at=now - timedelta(hours=1),
    )
    mem.set_mule_score(tenant_id=tenant_id, account_id=payee_acct_id, score=0.72)
    mem.set_consortium_level(net_id=payee_net_id, level="SUSPECT")
    mem.set_mobile_risk(
        net_id=payee_net_id,
        level="HIGH",
        expires_at=now + timedelta(hours=2),
        revoked=True,
    )

    await mem.record_payment_attempt(
        PaymentAttemptEvent(
            tenant_id=tenant_id,
            payer_account_id=payer_id,
            decision_id=uuid4(),
            amount_paise=500_000,
            payee_bidx=payee_bidx,
            at=now - timedelta(minutes=20),
            is_new_payee=True,
        )
    )
    await mem.record_payment_executed(
        PaymentExecutedEvent(
            tenant_id=tenant_id,
            payer_account_id=payer_id,
            payee_bidx=payee_bidx,
            amount_paise=500_000,
            at=now - timedelta(minutes=19),
        )
    )
    mem.set_whitelist(
        tenant_id=tenant_id,
        payer_account_id=payer_id,
        payee_bidx=vpa_bidx,
        effective_at=now - timedelta(minutes=5),
    )

    res = await mem.read_scoring_features(
        FeatureReadQuery(
            tenant_id=tenant_id,
            payer_account_id=payer_id,
            payer_customer_id=cust_id,
            payee_bidx=payee_bidx,
            payee_net_id=payee_net_id,
            now=now,
        )
    )
    f = res.features
    assert f.liquidity_event_72h is True
    assert f.first_time_payee is False
    assert f.payee_payment_count == 1
    assert f.payee_total_paise == 500_000
    assert f.payee_whitelisted_effective is True
    assert f.payee_local_mule_score == pytest.approx(0.72)
    assert f.payee_consortium_level == "SUSPECT"
    assert f.payee_mobile_risk_level == "HIGH"
    assert f.payee_revoked_mobile is True
    assert f.payee_account_age_days == 10
    assert f.payee_verified_merchant is True
    assert f.payer_amount_stats_n == 1
    assert f.payer_median_daily_outflow_30d_paise == 500_000


async def test_redis_write_and_cache_methods() -> None:
    """Exercise RedisFeatureStore write helpers, Welford update, and Resilient write error path."""
    fake_redis: Any = _FakeRedisClient(raise_noscript_once=True)
    rds = RedisFeatureStore(fake_redis)
    tenant_id = uuid4()
    payer_id = uuid4()
    bidx = b"\x55" * 32
    net_id = b"\x66" * 32
    now = datetime(2026, 12, 4, 15, 0, tzinfo=UTC)

    await rds.record_payment_attempt(
        PaymentAttemptEvent(
            tenant_id=tenant_id,
            payer_account_id=payer_id,
            decision_id=uuid4(),
            amount_paise=100_000,
            payee_bidx=bidx,
            at=now - timedelta(minutes=5),
            is_new_payee=True,
        )
    )
    await rds.record_payment_executed(
        PaymentExecutedEvent(
            tenant_id=tenant_id,
            payer_account_id=payer_id,
            payee_bidx=bidx,
            amount_paise=100_000,
            at=now - timedelta(minutes=4),
        )
    )
    await rds.set_payee_edge_cache(
        tenant_id=tenant_id,
        payer_account_id=payer_id,
        payee_bidx=bidx,
        payload={"payment_count": 2, "total_paise": 200_000, "whitelist_effective_ms": None},
    )
    await rds.set_liquidity_last(tenant_id=tenant_id, payer_account_id=payer_id, occurred_at=now)
    await rds.set_median_daily_30d(tenant_id=tenant_id, payer_account_id=payer_id, median_paise=150_000)
    await rds.set_mule_cache(
        tenant_id=tenant_id,
        identifier_bidx=bidx,
        payload={
            "score": 0.4,
            "opened_at_ms": 0,
            "account_type_class": "SAVINGS",
            "verified_merchant": False,
        },
    )
    await rds.set_consortium_cache(net_id=net_id, risk_level="WATCH")
    await rds.set_mobile_risk_cache(net_id=net_id, level="MEDIUM", expires_at=None, revoked=False)

    res = await rds.read_scoring_features(
        FeatureReadQuery(
            tenant_id=tenant_id,
            payer_account_id=payer_id,
            payer_customer_id=uuid4(),
            payee_bidx=bidx,
            payee_net_id=net_id,
            now=now,
        )
    )
    assert res.features.out_count_1h == 1
    assert res.features.payer_amount_stats_n == 1

    class _BoomStore(InMemoryFeatureStore):
        async def record_payment_attempt(self, _e: PaymentAttemptEvent) -> None:
            raise RuntimeError("write err")

        async def record_payment_executed(self, _e: PaymentExecutedEvent) -> None:
            raise RuntimeError("write err")

    resilient = ResilientFeatureStore(primary=_BoomStore(), fallback=rds, timeout_ms=10)
    await resilient.record_payment_attempt(
        PaymentAttemptEvent(
            tenant_id=tenant_id,
            payer_account_id=payer_id,
            decision_id=uuid4(),
            amount_paise=10_000,
            payee_bidx=bidx,
            at=now,
            is_new_payee=False,
        )
    )
    await resilient.record_payment_executed(
        PaymentExecutedEvent(
            tenant_id=tenant_id,
            payer_account_id=payer_id,
            payee_bidx=bidx,
            amount_paise=10_000,
            at=now,
        )
    )
    mvec = await resilient.compute_mule_features(tenant_id=tenant_id, account_id=payer_id, now=now)
    assert mvec.distinct_payers_24h == 0


async def test_postgres_feature_store_with_stub_engine() -> None:
    """Exercise PostgresFeatureStore SQL orchestration with a deterministic connection stub."""
    now = datetime(2026, 12, 4, 15, 0, tzinfo=UTC)
    tenant_id = uuid4()
    payer_id = uuid4()
    cust_id = uuid4()
    payee_acct_id = uuid4()
    payee_bidx = b"\xaa" * 32
    payee_net_id = b"\xbb" * 32

    class _FakeResult:
        def __init__(self, rows: list[Any], scalar_val: Any = None) -> None:
            self._rows = rows
            self._scalar = scalar_val

        def all(self) -> list[Any]:
            return self._rows

        def first(self) -> Any:
            return self._rows[0] if self._rows else None

        def scalar_one(self) -> Any:
            return self._scalar

    results_scoring = [
        _FakeResult([]),  # SET LOCAL ROLE prahari_api
        _FakeResult([]),  # set_config tenant_id
        _FakeResult([(200_000, now - timedelta(minutes=15))]),  # pd_rows
        _FakeResult([], scalar_val=2),  # new_payees_7d
        _FakeResult([(150_000, now - timedelta(days=1))]),  # settled_debits
        _FakeResult([SimpleNamespace(id=uuid4())]),  # liq_row
        _FakeResult(
            [
                SimpleNamespace(
                    payment_count=3, total_paise=450_000, whitelist_effective_at=now - timedelta(hours=1)
                )
            ]
        ),  # edge_row
        _FakeResult(
            [SimpleNamespace(id=payee_acct_id, opened_at=now - timedelta(days=45), account_type="SAVINGS")]
        ),  # payee_acct
        _FakeResult([SimpleNamespace(score=0.61)]),  # mule_score
        _FakeResult(
            [SimpleNamespace(risk_level="SUSPECT", mobile_risk_level="HIGH", revoked=True)]
        ),  # consortium_lookup: level, mobile risk and revocation in one call
    ]

    results_mule = [
        _FakeResult([]),  # SET LOCAL ROLE prahari_api
        _FakeResult([]),  # set_config
        _FakeResult(
            [
                SimpleNamespace(
                    opened_at=now - timedelta(days=150),
                    declared_profile={"expected_monthly_credit_paise": 500_000},
                )
            ]
        ),
        _FakeResult(
            [
                SimpleNamespace(
                    direction="CREDIT",
                    amount_paise=300_000,
                    occurred_at=now - timedelta(hours=2),
                    counterparty_net_id=b"\x01" * 32,
                    counterparty_bidx=None,
                    counterparty_bank_code="PRBA",
                    device_bidx=b"\xd1" * 32,
                ),
                SimpleNamespace(
                    direction="DEBIT",
                    amount_paise=250_000,
                    occurred_at=now - timedelta(hours=1, minutes=30),
                    counterparty_net_id=None,
                    counterparty_bidx=b"\x02" * 32,
                    counterparty_bank_code=None,
                    device_bidx=b"\xd2" * 32,
                ),
            ]
        ),
    ]

    class _StubConn:
        def __init__(self, queue: list[_FakeResult]) -> None:
            self._queue = queue

        async def execute(self, _stmt: Any, _params: Any = None) -> _FakeResult:
            return self._queue.pop(0)

    class _StubTxCtx:
        def __init__(self, conn: _StubConn) -> None:
            self._conn = conn

        async def __aenter__(self) -> _StubConn:
            return self._conn

        async def __aexit__(self, *_args: Any) -> None:
            return None

    class _StubEngine:
        def __init__(self, queues: list[list[_FakeResult]]) -> None:
            self._queues = queues

        def begin(self) -> _StubTxCtx:
            return _StubTxCtx(_StubConn(self._queues.pop(0)))

    stub_engine: Any = _StubEngine([results_scoring, results_mule])
    pg = PostgresFeatureStore(stub_engine)

    q = FeatureReadQuery(
        tenant_id=tenant_id,
        payer_account_id=payer_id,
        payer_customer_id=cust_id,
        payee_bidx=payee_bidx,
        payee_net_id=payee_net_id,
        now=now,
    )
    res = await pg.read_scoring_features(q)
    assert res.source == "postgres"
    assert res.features.out_count_1h == 1
    assert res.features.new_payees_7d == 2
    assert res.features.liquidity_event_72h is True
    assert res.features.payee_consortium_level == "SUSPECT"
    assert res.features.payee_mobile_risk_level == "HIGH"
    assert res.features.payee_revoked_mobile is True

    await pg.record_payment_attempt(
        PaymentAttemptEvent(
            tenant_id=tenant_id,
            payer_account_id=payer_id,
            decision_id=uuid4(),
            amount_paise=100,
            payee_bidx=payee_bidx,
            at=now,
            is_new_payee=False,
        )
    )
    await pg.record_payment_executed(
        PaymentExecutedEvent(
            tenant_id=tenant_id,
            payer_account_id=payer_id,
            payee_bidx=payee_bidx,
            amount_paise=100,
            at=now,
        )
    )

    mvec = await pg.compute_mule_features(tenant_id=tenant_id, account_id=payee_acct_id, now=now)
    assert mvec.account_age_days == 150
    assert mvec.credits_24h_count == 1
    assert mvec.pass_through_ratio_1h == pytest.approx(250_000 / 300_000)
    assert mvec.dormant_reactivated is True
    assert mvec.new_device_before_burst is True
