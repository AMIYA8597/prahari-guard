"""Reference-signal overlay: live scoring must see Postgres-owned risk signals (P0 fix).

Redis owns streaming counters only. Consortium, mobile risk, mule score, payee account
attributes, whitelist, liquidity, 30-day outflow median and payee edge history come from
Postgres, and an unavailable reference read must surface as `degraded=True`.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy.dialects import postgresql

from prahari.adapters.db.repositories.payments_repo import PostgresPaymentsRepository
from prahari.adapters.features.memory import InMemoryFeatureStore
from prahari.adapters.features.postgres_store import PostgresFeatureStore
from prahari.adapters.features.redis_store import RedisFeatureStore
from prahari.adapters.features.resilient import ResilientFeatureStore, merge_reference_signals
from prahari.domain.enums import ActorType, PaymentState
from prahari.domain.features.schema import FeatureSchemaFs1
from prahari.ports.feature_store import (
    REFERENCE_SIGNAL_FIELDS,
    FeatureReadQuery,
    FeatureReadResult,
    ReferenceSignals,
)
from prahari.ports.payments import PaymentEventRecord, TransitionDecisionCommand
from prahari.workers.bootstrap import build_feature_store
from tests.conftest import make_test_settings

_NOW = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)


def _query(*, net_id: bytes | None = b"\xbb" * 32) -> FeatureReadQuery:
    return FeatureReadQuery(
        tenant_id=uuid4(),
        payer_account_id=uuid4(),
        payer_customer_id=uuid4(),
        payee_bidx=b"\xaa" * 32,
        payee_net_id=net_id,
        now=_NOW,
    )


def _ref(**overrides: Any) -> ReferenceSignals:
    values: dict[str, Any] = {
        "liquidity_event_72h": True,
        "payer_median_daily_outflow_30d_paise": 120_000,
        "payee_payment_count": 0,
        "payee_total_paise": 0,
        "payee_whitelisted_effective": False,
        "payee_local_mule_score": 0.82,
        "payee_consortium_level": "CONFIRMED_MULE",
        "payee_mobile_risk_level": "HIGH",
        "payee_revoked_mobile": True,
        "payee_account_age_days": 3,
        "payee_account_type_class": "INDIVIDUAL",
        "payee_verified_merchant": False,
    }
    values.update(overrides)
    return ReferenceSignals(**values)


# What the Redis Lua script returns when the reference caches were never populated.
_REDIS_COLD = FeatureSchemaFs1(
    out_count_1h=2,
    out_sum_1h_paise=300_000,
    out_count_24h=4,
    out_sum_24h_paise=500_000,
    payer_amount_stats_n=10,
    payer_amount_mean_log=7.1,
    payer_amount_m2_log=3.3,
    liquidity_event_72h=False,
    first_time_payee=True,
    payee_payment_count=0,
    payee_total_paise=0,
    payee_whitelisted_effective=False,
    payee_local_mule_score=None,
    payee_consortium_level=None,
    payee_mobile_risk_level=None,
    payee_revoked_mobile=False,
    payee_account_age_days=None,
    payee_account_type_class="UNKNOWN",
    payee_verified_merchant=False,
)


class _StaticPrimary(InMemoryFeatureStore):
    def __init__(self, features: FeatureSchemaFs1, *, delay_s: float = 0.0, fail: bool = False) -> None:
        super().__init__()
        self._features = features
        self._delay_s = delay_s
        self._fail = fail

    async def read_scoring_features(self, query: FeatureReadQuery) -> FeatureReadResult:
        del query
        if self._delay_s:
            await asyncio.sleep(self._delay_s)
        if self._fail:
            msg = "simulated redis outage"
            raise ConnectionError(msg)
        return FeatureReadResult(features=self._features, degraded=False, source="redis")


class _Reference:
    def __init__(self, signals: ReferenceSignals | None, *, delay_s: float = 0.0) -> None:
        self._signals = signals
        self._delay_s = delay_s
        self.calls = 0
        self.cancelled = False

    async def read_reference_signals(self, query: FeatureReadQuery) -> ReferenceSignals:
        del query
        self.calls += 1
        try:
            if self._delay_s:
                await asyncio.sleep(self._delay_s)
        except asyncio.CancelledError:
            self.cancelled = True
            raise
        if self._signals is None:
            msg = "simulated postgres outage"
            raise ConnectionError(msg)
        return self._signals


def test_reference_fields_cover_every_reference_signal() -> None:
    assert set(REFERENCE_SIGNAL_FIELDS) - {"first_time_payee"} == set(ReferenceSignals.__slots__)
    assert set(REFERENCE_SIGNAL_FIELDS) <= set(FeatureSchemaFs1.__dataclass_fields__)


def test_merge_overlays_reference_signals_and_keeps_streaming_counters() -> None:
    merged = merge_reference_signals(_REDIS_COLD, _ref())

    # Streaming counters stay with Redis.
    assert merged.out_count_1h == 2
    assert merged.out_sum_24h_paise == 500_000
    assert merged.payer_amount_stats_n == 10
    # Reference signals come from Postgres, not the never-populated Redis caches.
    assert merged.payee_consortium_level == "CONFIRMED_MULE"
    assert merged.payee_mobile_risk_level == "HIGH"
    assert merged.payee_revoked_mobile is True
    assert merged.payee_local_mule_score == pytest.approx(0.82)
    assert merged.liquidity_event_72h is True
    assert merged.payer_median_daily_outflow_30d_paise == 120_000
    assert merged.payee_account_age_days == 3
    assert merged.payee_account_type_class == "INDIVIDUAL"
    assert merged.first_time_payee is True


def test_merge_takes_larger_payee_history_from_either_store() -> None:
    warm_redis = FeatureSchemaFs1(payee_payment_count=5, payee_total_paise=900_000, first_time_payee=False)
    merged = merge_reference_signals(warm_redis, _ref(payee_payment_count=0, payee_total_paise=0))
    assert (merged.payee_payment_count, merged.payee_total_paise, merged.first_time_payee) == (
        5,
        900_000,
        False,
    )

    merged = merge_reference_signals(_REDIS_COLD, _ref(payee_payment_count=2, payee_total_paise=40_000))
    assert (merged.payee_payment_count, merged.payee_total_paise, merged.first_time_payee) == (
        2,
        40_000,
        False,
    )


async def test_resilient_store_merges_reference_signals_without_degrading() -> None:
    ref = _Reference(_ref())
    store = ResilientFeatureStore(primary=_StaticPrimary(_REDIS_COLD), reference=ref, timeout_ms=50)

    res = await store.read_scoring_features(_query())

    assert res.degraded is False
    assert res.source == "redis"
    assert res.features.payee_consortium_level == "CONFIRMED_MULE"
    assert res.features.payee_revoked_mobile is True
    assert res.features.out_count_1h == 2
    assert ref.calls == 1


@pytest.mark.parametrize("reference", [_Reference(None), _Reference(_ref(), delay_s=0.5)])
async def test_reference_failure_or_timeout_marks_snapshot_degraded(reference: _Reference) -> None:
    store = ResilientFeatureStore(
        primary=_StaticPrimary(_REDIS_COLD),
        reference=reference,
        timeout_ms=50,
        reference_timeout_ms=20,
    )

    res = await store.read_scoring_features(_query())

    assert res.degraded is True
    assert res.source == "redis"
    assert res.features.out_count_1h == 2
    assert res.features.payee_consortium_level is None


async def test_primary_failure_uses_fallback_and_cancels_reference_read() -> None:
    fallback_features = FeatureSchemaFs1(out_count_1h=9, payee_consortium_level="SUSPECT")

    class _Fallback(InMemoryFeatureStore):
        async def read_scoring_features(self, query: FeatureReadQuery) -> FeatureReadResult:
            del query
            return FeatureReadResult(features=fallback_features, degraded=False, source="postgres")

    ref = _Reference(_ref(), delay_s=5.0)
    store = ResilientFeatureStore(
        primary=_StaticPrimary(_REDIS_COLD, delay_s=0.01, fail=True),
        fallback=_Fallback(),
        reference=ref,
        timeout_ms=50,
        reference_timeout_ms=10_000,
    )

    res = await store.read_scoring_features(_query())

    assert res.degraded is True
    assert res.source == "postgres"
    assert res.features == fallback_features
    assert ref.cancelled is True


async def test_without_reference_reader_behaviour_is_unchanged() -> None:
    store = ResilientFeatureStore(primary=_StaticPrimary(_REDIS_COLD), timeout_ms=50)
    res = await store.read_scoring_features(_query())
    assert res.degraded is False
    assert res.features == _REDIS_COLD


class _FakeResult:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def all(self) -> list[Any]:
        return self._rows

    def first(self) -> Any:
        return self._rows[0] if self._rows else None


class _QueueConn:
    def __init__(self, queue: list[_FakeResult]) -> None:
        self._queue = queue
        self.executed = 0

    async def execute(self, _stmt: Any, _params: Any = None) -> _FakeResult:
        self.executed += 1
        return self._queue.pop(0)


class _Tx:
    def __init__(self, conn: Any) -> None:
        self._conn = conn

    async def __aenter__(self) -> Any:
        return self._conn

    async def __aexit__(self, *_args: Any) -> None:
        return None


class _Engine:
    def __init__(self, conn: Any) -> None:
        self._conn = conn

    def begin(self) -> _Tx:
        return _Tx(self._conn)


async def test_postgres_read_reference_signals_skips_velocity_and_welford_scans() -> None:
    q = _query()
    payee_acct_id = uuid4()
    # IST days: two debits on one day (100k + 50k) and one on another day (30k) -> median 90k.
    debits = [
        (100_000, _NOW - timedelta(days=2)),
        (50_000, _NOW - timedelta(days=2, minutes=5)),
        (30_000, _NOW - timedelta(days=5)),
    ]
    conn = _QueueConn(
        [
            _FakeResult([]),  # set_config app.tenant_id
            _FakeResult([]),  # set_config app.scope
            _FakeResult([SimpleNamespace(id=uuid4())]),  # liquidity within 72h
            _FakeResult(debits),  # 30d settled debits for the median only
            _FakeResult(
                [SimpleNamespace(payment_count=4, total_paise=80_000, whitelist_effective_at=_NOW)]
            ),  # payee edge
            _FakeResult(
                [
                    SimpleNamespace(
                        id=payee_acct_id, opened_at=_NOW - timedelta(days=10), account_type="SAVINGS"
                    )
                ]
            ),  # payee account
            _FakeResult([SimpleNamespace(score=0.4)]),  # mule score
            # One SECURITY DEFINER consortium_lookup returns all three hub-scoped signals.
            _FakeResult([SimpleNamespace(risk_level="SUSPECT", mobile_risk_level="MEDIUM", revoked=False)]),
        ]
    )
    store = PostgresFeatureStore(_Engine(conn))  # type: ignore[arg-type]  # stub engine

    ref = await store.read_reference_signals(q)

    assert conn.executed == 8  # tenant ctx, liquidity, median, edge, account, mule, lookup
    assert ref == ReferenceSignals(
        liquidity_event_72h=True,
        payer_median_daily_outflow_30d_paise=90_000,
        payee_payment_count=4,
        payee_total_paise=80_000,
        payee_whitelisted_effective=True,
        payee_local_mule_score=0.4,
        payee_consortium_level="SUSPECT",
        payee_mobile_risk_level="MEDIUM",
        payee_revoked_mobile=False,
        payee_account_age_days=10,
        payee_account_type_class="SAVINGS",
        payee_verified_merchant=False,
    )


@pytest.mark.parametrize(("impl", "expects_fallback"), [("resilient", True), ("redis", False)])
def test_build_feature_store_wires_postgres_reference_reader_with_redis(
    impl: str, expects_fallback: bool
) -> None:
    settings = make_test_settings(FEATURE_STORE_IMPL=impl, FEATURE_STORE_REFERENCE_TIMEOUT_MS=70)
    store = build_feature_store(settings, db_engine=object(), redis_client=object())  # type: ignore[arg-type]  # stub engine

    assert isinstance(store, ResilientFeatureStore)
    assert isinstance(store._primary, RedisFeatureStore)
    assert isinstance(store._reference, PostgresFeatureStore)
    assert isinstance(store._fallback, PostgresFeatureStore) is expects_fallback
    assert store._reference_timeout_seconds == pytest.approx(0.07)
    # Mule features always come from Postgres, even in redis-only mode (no invented zeros).
    mule_target = store._fallback or store._reference
    assert isinstance(mule_target, PostgresFeatureStore)


def _decision_row(tenant_id: Any, decision_id: Any, payer_id: Any, state: PaymentState) -> SimpleNamespace:
    return SimpleNamespace(
        id=decision_id,
        tenant_id=tenant_id,
        created_at=_NOW,
        txn_ref="TXN-EDGE-1",
        payer_account_id=payer_id,
        payer_customer_id=uuid4(),
        payee_bidx=b"\xaa" * 32,
        payee_net_id=None,
        amount_paise=250_000,
        rail="UPI",
        action="ALLOW",
        obligations=[],
        delay_seconds=None,
        reason_codes=[],
        payer_score=0.1,
        payee_score=None,
        payer_model="baseline_payer@1.0.0",
        payee_model=None,
        policy_version="2026.12.0",
        policy_hash="h",
        feature_schema_version="fs-1",
        feature_snapshot={},
        degraded=False,
        server_latency_ms=3.0,
        state=state.value,
        state_changed_at=_NOW,
        release_at=None,
        confirm_expires_at=None,
        next_deadline_at=None,
        version=3,
    )


class _RecordingConn:
    def __init__(self, decision_row: SimpleNamespace) -> None:
        self._row = decision_row
        self.statements: list[Any] = []

    async def execute(self, stmt: Any, _params: Any = None) -> _FakeResult:
        self.statements.append(stmt)
        sql = str(stmt).lstrip().upper()
        if sql.startswith("UPDATE") and "PAYMENT_DECISIONS" in sql:
            return _FakeResult([self._row])
        return _FakeResult([])

    def payee_edge_upserts(self) -> list[Any]:
        return [
            s
            for s in self.statements
            if str(s).lstrip().upper().startswith("INSERT") and "PAYEE_EDGES" in str(s).upper()
        ]


async def _transition(to_state: PaymentState) -> _RecordingConn:
    tenant_id, decision_id, payer_id = uuid4(), uuid4(), uuid4()
    conn = _RecordingConn(_decision_row(tenant_id, decision_id, payer_id, to_state))
    repo = PostgresPaymentsRepository(_Engine(conn), cursor_signing_key=b"k" * 32)  # type: ignore[arg-type]  # stub engine
    await repo.transition_decision(
        TransitionDecisionCommand(
            tenant_id=tenant_id,
            decision_id=decision_id,
            expected_version=2,
            to_state=to_state,
            state_changed_at=_NOW,
            release_at=None,
            confirm_expires_at=None,
            next_deadline_at=None,
            event_record=PaymentEventRecord(
                id=uuid4(),
                tenant_id=tenant_id,
                decision_id=decision_id,
                from_state=PaymentState.APPROVED,
                to_state=to_state,
                event="OUTCOME",
                actor_type=ActorType.API_CLIENT,
                actor_id="client:test",
                effective_at=_NOW,
                recorded_at=_NOW,
                details={},
            ),
            outbox_topic=None,
            outbox_payload={},
            request_id=None,
        )
    )
    return conn


async def test_executed_transition_upserts_payee_edge_in_same_transaction() -> None:
    conn = await _transition(PaymentState.EXECUTED)

    upserts = conn.payee_edge_upserts()
    assert len(upserts) == 1
    compiled = upserts[0].compile(dialect=postgresql.dialect())
    sql = str(compiled)
    assert "ON CONFLICT (tenant_id, payer_account_id, payee_bidx) DO UPDATE" in sql
    assert "payment_count = (prahari.payee_edges.payment_count + %(payment_count_1)s" in sql
    assert "total_paise = (prahari.payee_edges.total_paise + excluded.total_paise)" in sql
    # A whitelist-created edge keeps its first_seen_at and whitelist columns on conflict.
    set_clause = sql.split("DO UPDATE SET", 1)[1]
    assert "first_seen_at" not in set_clause
    assert "whitelist" not in set_clause
    params = compiled.params
    assert params["payment_count"] == 1
    assert params["payment_count_1"] == 1
    assert params["total_paise"] == 250_000
    assert params["payee_bidx"] == b"\xaa" * 32
    assert params["first_seen_at"] == _NOW


async def test_non_executed_transition_does_not_touch_payee_edges() -> None:
    conn = await _transition(PaymentState.FAILED)
    assert conn.payee_edge_upserts() == []
