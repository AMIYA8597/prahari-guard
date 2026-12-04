"""Redis FeatureStore adapter using features_v1.lua (EVALSHA + NOSCRIPT reload) and HyperLogLog."""

from __future__ import annotations

import json
import math
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from redis.asyncio import Redis
from redis.exceptions import NoScriptError

from prahari.domain.features.schema import FeatureSchemaFs1, MuleFeatureVector
from prahari.domain.features.streaming import MS_PER_DAY, Welford, hour_bucket_utc
from prahari.ports.feature_store import (
    FeatureReadQuery,
    FeatureReadResult,
    PaymentAttemptEvent,
    PaymentExecutedEvent,
)

_LUA_PATH = Path(__file__).with_name("lua") / "features_v1.lua"
_FEATURES_LUA: str = _LUA_PATH.read_text(encoding="utf-8")

_RECORD_ATTEMPT_LUA = """
redis.call("ZADD", KEYS[1], ARGV[1], ARGV[2])
redis.call("ZREMRANGEBYSCORE", KEYS[1], "-inf", ARGV[3])
redis.call("EXPIRE", KEYS[1], 90000)

redis.call("HINCRBY", KEYS[2], "c:" .. ARGV[4], 1)
redis.call("HINCRBY", KEYS[2], "s:" .. ARGV[4], tonumber(ARGV[5]))
if ARGV[6] == "1" then
    redis.call("HINCRBY", KEYS[2], "np:" .. ARGV[4], 1)
end
redis.call("EXPIRE", KEYS[2], 691200)
return 1
"""


def _coerce_opt_int(val: Any) -> int | None:
    return None if val is None else int(val)


def _coerce_opt_float(val: Any) -> float | None:
    return None if val is None else float(val)


def _coerce_opt_bool(val: Any) -> bool | None:
    return None if val is None else bool(val)


def _coerce_opt_str(val: Any) -> str | None:
    return None if val is None else str(val)


class RedisFeatureStore:
    """Async Redis FeatureStore backed by `features_v1.lua` for 1-round-trip reads."""

    def __init__(self, client: Redis) -> None:
        self._redis = client
        self._eval_sha: str | None = None
        self._attempt_sha: str | None = None

    async def _ensure_loaded(self) -> str:
        if self._eval_sha is None:
            sha = await self._redis.script_load(_FEATURES_LUA)
            self._eval_sha = sha.decode() if isinstance(sha, bytes) else str(sha)
        return self._eval_sha

    async def _ensure_attempt_loaded(self) -> str:
        if self._attempt_sha is None:
            sha = await self._redis.script_load(_RECORD_ATTEMPT_LUA)
            self._attempt_sha = sha.decode() if isinstance(sha, bytes) else str(sha)
        return self._attempt_sha

    def _keys_for_read(self, tenant_id: UUID, payer_account_id: UUID) -> list[str]:
        t = str(tenant_id)
        p = str(payer_account_id)
        return [
            f"vel:{t}:{p}",
            f"vel7:{t}:{p}",
            f"welford:{t}:{p}",
            f"edges:{t}:{p}",
            f"mule_cache:{t}",
            "consortium_cache",
            "mobile_risk_cache",
        ]

    async def read_scoring_features(self, query: FeatureReadQuery) -> FeatureReadResult:
        """Execute `features_v1.lua` in one round trip via EVALSHA (reloading on NOSCRIPT)."""
        now_ms = int(query.now.timestamp() * 1000)
        keys = self._keys_for_read(query.tenant_id, query.payer_account_id)
        args = [
            str(now_ms),
            query.payee_bidx.hex(),
            query.payee_net_id.hex() if query.payee_net_id else "",
        ]

        sha = await self._ensure_loaded()
        try:
            raw = await self._redis.evalsha(sha, len(keys), *keys, *args)
        except NoScriptError:
            self._eval_sha = None
            sha = await self._ensure_loaded()
            raw = await self._redis.evalsha(sha, len(keys), *keys, *args)

        text = raw.decode("utf-8") if isinstance(raw, bytes) else str(raw)
        data: dict[str, Any] = json.loads(text)

        features = FeatureSchemaFs1(
            out_count_1h=_coerce_opt_int(data.get("out_count_1h")),
            out_sum_1h_paise=_coerce_opt_int(data.get("out_sum_1h_paise")),
            out_count_24h=_coerce_opt_int(data.get("out_count_24h")),
            out_sum_24h_paise=_coerce_opt_int(data.get("out_sum_24h_paise")),
            out_count_7d=_coerce_opt_int(data.get("out_count_7d")),
            out_sum_7d_paise=_coerce_opt_int(data.get("out_sum_7d_paise")),
            new_payees_7d=_coerce_opt_int(data.get("new_payees_7d")),
            payer_amount_stats_n=_coerce_opt_int(data.get("payer_amount_stats_n")),
            payer_amount_mean_log=_coerce_opt_float(data.get("payer_amount_mean_log")),
            payer_amount_m2_log=_coerce_opt_float(data.get("payer_amount_m2_log")),
            payer_median_daily_outflow_30d_paise=_coerce_opt_int(
                data.get("payer_median_daily_outflow_30d_paise")
            ),
            liquidity_event_72h=_coerce_opt_bool(data.get("liquidity_event_72h")),
            first_time_payee=_coerce_opt_bool(data.get("first_time_payee")),
            payee_payment_count=_coerce_opt_int(data.get("payee_payment_count")),
            payee_total_paise=_coerce_opt_int(data.get("payee_total_paise")),
            payee_whitelisted_effective=_coerce_opt_bool(data.get("payee_whitelisted_effective")),
            payee_local_mule_score=_coerce_opt_float(data.get("payee_local_mule_score")),
            payee_consortium_level=_coerce_opt_str(data.get("payee_consortium_level")),
            payee_mobile_risk_level=_coerce_opt_str(data.get("payee_mobile_risk_level")),
            payee_revoked_mobile=_coerce_opt_bool(data.get("payee_revoked_mobile")),
            payee_account_age_days=_coerce_opt_int(data.get("payee_account_age_days")),
            payee_account_type_class=_coerce_opt_str(data.get("payee_account_type_class")),
            payee_verified_merchant=_coerce_opt_bool(data.get("payee_verified_merchant")),
        )
        return FeatureReadResult(features=features, degraded=False, source="redis")

    async def record_payment_attempt(self, event: PaymentAttemptEvent) -> None:
        """Record attempt into zset and 7d hourly rollup hash atomically."""
        at_ms = int(event.at.timestamp() * 1000)
        cutoff_24h = at_ms - MS_PER_DAY - 1
        bucket = hour_bucket_utc(at_ms)
        t = str(event.tenant_id)
        p = str(event.payer_account_id)
        keys = [f"vel:{t}:{p}", f"vel7:{t}:{p}"]
        args = [
            str(at_ms),
            f"{event.decision_id}:{event.amount_paise}",
            str(cutoff_24h),
            str(bucket),
            str(event.amount_paise),
            "1" if event.is_new_payee else "0",
        ]
        sha = await self._ensure_attempt_loaded()
        try:
            await self._redis.evalsha(sha, len(keys), *keys, *args)
        except NoScriptError:
            self._attempt_sha = None
            sha = await self._ensure_attempt_loaded()
            await self._redis.evalsha(sha, len(keys), *keys, *args)

    async def record_payment_executed(self, event: PaymentExecutedEvent) -> None:
        """Update Welford hash and payee edge entry in Redis."""
        t = str(event.tenant_id)
        p = str(event.payer_account_id)
        w_key = f"welford:{t}:{p}"
        e_key = f"edges:{t}:{p}"
        raw_w = await self._redis.hgetall(w_key)
        w_map = {
            (k.decode() if isinstance(k, bytes) else str(k)): (v.decode() if isinstance(v, bytes) else str(v))
            for k, v in raw_w.items()
        }
        cur = Welford(
            n=int(w_map["n"]) if "n" in w_map else 0,
            mean=float(w_map["mean"]) if "mean" in w_map else 0.0,
            m2=float(w_map["m2"]) if "m2" in w_map else 0.0,
        )
        nxt = cur.push(math.log1p(max(event.amount_paise, 0) / 100.0))
        await self._redis.hset(
            w_key,
            mapping={"n": str(nxt.n), "mean": repr(nxt.mean), "m2": repr(nxt.m2)},
        )

        bhex = event.payee_bidx.hex()
        raw_edge = await self._redis.hget(e_key, bhex)
        edge_dict: dict[str, Any] = json.loads(raw_edge) if raw_edge else {}
        edge_dict["payment_count"] = int(edge_dict.get("payment_count", 0)) + 1
        edge_dict["total_paise"] = int(edge_dict.get("total_paise", 0)) + event.amount_paise
        edge_dict["last_paid_ms"] = int(event.at.timestamp() * 1000)
        await self._redis.hset(e_key, bhex, json.dumps(edge_dict))

    async def set_payee_edge_cache(
        self,
        *,
        tenant_id: UUID,
        payer_account_id: UUID,
        payee_bidx: bytes,
        payload: dict[str, Any],
    ) -> None:
        """Populate payee edge cache field in Redis."""
        e_key = f"edges:{tenant_id}:{payer_account_id}"
        await self._redis.hset(e_key, payee_bidx.hex(), json.dumps(payload))

    async def set_liquidity_last(
        self,
        *,
        tenant_id: UUID,
        payer_account_id: UUID,
        occurred_at: datetime,
    ) -> None:
        """Set latest liquidity event timestamp in payer Welford/context hash."""
        w_key = f"welford:{tenant_id}:{payer_account_id}"
        await self._redis.hset(w_key, "liquidity_last_ms", str(int(occurred_at.timestamp() * 1000)))

    async def set_median_daily_30d(
        self,
        *,
        tenant_id: UUID,
        payer_account_id: UUID,
        median_paise: int | None,
    ) -> None:
        """Cache precomputed 30d daily median outflow in payer hash."""
        w_key = f"welford:{tenant_id}:{payer_account_id}"
        if median_paise is not None:
            await self._redis.hset(w_key, "median_daily_30d_paise", str(median_paise))

    async def set_mule_cache(
        self,
        *,
        tenant_id: UUID,
        identifier_bidx: bytes,
        payload: dict[str, Any],
    ) -> None:
        """Cache local payee mule & account attributes."""
        await self._redis.hset(f"mule_cache:{tenant_id}", identifier_bidx.hex(), json.dumps(payload))

    async def set_consortium_cache(self, *, net_id: bytes, risk_level: str) -> None:
        """Cache consortium risk level."""
        await self._redis.hset("consortium_cache", net_id.hex(), risk_level)

    async def set_mobile_risk_cache(
        self,
        *,
        net_id: bytes,
        level: str | None,
        expires_at: datetime | None,
        revoked: bool,
    ) -> None:
        """Cache mobile risk tier and revocation flag."""
        payload = {
            "level": level,
            "expires_at_ms": int(expires_at.timestamp() * 1000) if expires_at is not None else None,
            "revoked": revoked,
        }
        await self._redis.hset("mobile_risk_cache", net_id.hex(), json.dumps(payload))

    async def pfadd_distinct_payer(
        self,
        *,
        tenant_id: UUID,
        account_id: UUID,
        payer_net_id: bytes,
        occurred_at: datetime,
    ) -> None:
        """Record distinct payer into daily HyperLogLog (`dp:{tenant}:{account}:{yyyymmdd}`)."""
        day = occurred_at.strftime("%Y%m%d")
        key = f"dp:{tenant_id}:{account_id}:{day}"
        await self._redis.pfadd(key, payer_net_id.hex())
        await self._redis.expire(key, 3 * 86400)

    async def pfcount_distinct_payers_24h(
        self,
        *,
        tenant_id: UUID,
        account_id: UUID,
        now: datetime,
    ) -> int:
        """Estimate distinct payers over ~24h using today + yesterday HyperLogLog union (S9.4)."""
        today = now.strftime("%Y%m%d")
        yesterday_ts = datetime.fromtimestamp(now.timestamp() - 86400, tz=now.tzinfo)
        yesterday = yesterday_ts.strftime("%Y%m%d")
        k1 = f"dp:{tenant_id}:{account_id}:{today}"
        k2 = f"dp:{tenant_id}:{account_id}:{yesterday}"
        return int(await self._redis.pfcount(k1, k2))

    async def compute_mule_features(
        self,
        *,
        tenant_id: UUID,
        account_id: UUID,
        now: datetime,
    ) -> MuleFeatureVector:
        """Return minimal HyperLogLog-backed counts (full dwell comes from Postgres in workers)."""
        distinct = await self.pfcount_distinct_payers_24h(
            tenant_id=tenant_id,
            account_id=account_id,
            now=now,
        )
        return MuleFeatureVector(
            account_age_days=0,
            credits_24h_count=0,
            credits_24h_paise=0,
            distinct_payers_24h=distinct,
            distinct_payer_banks_24h=0,
            pass_through_ratio_1h=None,
            median_dwell_minutes=None,
            credits_30d_paise=0,
            declared_ratio_30d=None,
            dormant_reactivated=False,
            new_device_before_burst=False,
        )
