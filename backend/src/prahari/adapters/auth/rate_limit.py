"""GCRA rate limiter (Redis Lua + single-instance in-memory fallback) per Section S9.16."""

from __future__ import annotations

import asyncio
import math
from typing import Any

from redis.asyncio import Redis
from redis.exceptions import NoScriptError

from prahari.core.logging import get_logger
from prahari.core.metrics import FEATURE_STORE_ERRORS_TOTAL
from prahari.ports.auth import RateLimitDecision

_logger = get_logger(__name__)

_GCRA_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local emission = tonumber(ARGV[2])
local burst_tol = tonumber(ARGV[3])
local burst_cap = tonumber(ARGV[4])
local ttl_sec = tonumber(ARGV[5])
if now == nil or emission == nil or burst_tol == nil or burst_cap == nil or ttl_sec == nil then
  return redis.error_reply("ERR invalid gcra args")
end

local raw = redis.call('GET', key)
local tat = now
if raw then
  tat = tonumber(raw) or now
end
local new_tat = math.max(tat, now) + emission
local diff = new_tat - now
if diff > burst_tol + 1e-9 then
  local retry_after = math.max(1, math.ceil(diff - burst_tol))
  local reset_after = math.max(1, math.ceil(math.max(0, tat - now)))
  return {0, 0, reset_after, retry_after}
end
redis.call('SET', key, string.format('%.9f', new_tat), 'EX', math.max(1, math.floor(ttl_sec)))
local used = diff / emission
local remaining = math.max(0, math.floor(burst_cap - used + 1e-9))
local reset_after = math.max(1, math.ceil(diff))
return {1, remaining, reset_after, 0}
"""


_MAX_INMEMORY_RL_KEYS = 10_000
_PRUNE_INTERVAL_SECONDS = 1.0


class InMemoryGcraRateLimiter:
    """Thread/async-safe GCRA rate limiter for tests and single-instance fallback."""

    def __init__(self) -> None:
        # Insertion order doubles as recency order: entries are re-inserted on every update.
        self._tats: dict[str, float] = {}
        self._lock = asyncio.Lock()
        self._last_prune = -math.inf

    async def check(
        self,
        *,
        principal_key: str,
        route_class: str,
        rate_per_sec: int,
        burst: int,
        now_seconds: float,
    ) -> RateLimitDecision:
        emission = 1.0 / max(rate_per_sec, 1)
        burst_tol = burst * emission
        key = f"rl:{route_class}:{principal_key}"
        async with self._lock:
            if (
                len(self._tats) >= _MAX_INMEMORY_RL_KEYS
                and now_seconds - self._last_prune >= _PRUNE_INTERVAL_SECONDS
            ):
                # Full scan at most once per interval, never on every call.
                self._last_prune = now_seconds
                expired = [k for k, v in self._tats.items() if v <= now_seconds]
                for k in expired:
                    del self._tats[k]
            tat = self._tats.get(key, now_seconds)
            new_tat = max(tat, now_seconds) + emission
            diff = new_tat - now_seconds
            if diff > burst_tol + 1e-9:
                retry_after = max(1, math.ceil(diff - burst_tol))
                reset_after = max(1, math.ceil(max(0.0, tat - now_seconds)))
                return RateLimitDecision(
                    allowed=False,
                    limit=burst,
                    remaining=0,
                    reset_seconds=reset_after,
                    retry_after_seconds=retry_after,
                    source="memory_fallback",
                )
            self._tats.pop(key, None)
            if len(self._tats) >= _MAX_INMEMORY_RL_KEYS:
                # Hard bound: evict the least recently updated entry (O(1)).
                del self._tats[next(iter(self._tats))]
            self._tats[key] = new_tat
            remaining = max(0, math.floor(burst - (diff / emission) + 1e-9))
            reset_after = max(1, math.ceil(diff))
            return RateLimitDecision(
                allowed=True,
                limit=burst,
                remaining=remaining,
                reset_seconds=reset_after,
                retry_after_seconds=0,
                source="memory_fallback",
            )


class RedisGcraRateLimiter:
    """Distributed Redis Lua GCRA rate limiter with explicit fallback or fail-closed mode."""

    def __init__(
        self,
        redis_client: Redis | None,
        fallback: InMemoryGcraRateLimiter,
        *,
        timeout_seconds: float = 0.25,
        fail_closed: bool = False,
    ) -> None:
        self._redis = redis_client
        self._fallback = fallback
        self._timeout_seconds = max(0.02, timeout_seconds)
        self._fail_closed = fail_closed
        self._sha: str | None = None

    async def _load_sha(self, redis_client: Redis) -> str:
        loaded = await redis_client.script_load(_GCRA_LUA)
        sha = loaded.decode("utf-8") if isinstance(loaded, bytes) else str(loaded)
        self._sha = sha
        return sha

    async def _eval_gcra(self, redis_client: Redis, key: str, args: list[Any]) -> Any:
        sha = self._sha or await self._load_sha(redis_client)
        try:
            return await redis_client.evalsha(sha, 1, key, *args)
        except NoScriptError:
            sha = await self._load_sha(redis_client)
            return await redis_client.evalsha(sha, 1, key, *args)

    async def check(
        self,
        *,
        principal_key: str,
        route_class: str,
        rate_per_sec: int,
        burst: int,
        now_seconds: float,
    ) -> RateLimitDecision:
        if self._redis is None:
            if self._fail_closed:
                return RateLimitDecision(
                    allowed=False,
                    limit=burst,
                    remaining=0,
                    reset_seconds=1,
                    retry_after_seconds=1,
                    source="memory_fallback",
                )
            return await self._fallback.check(
                principal_key=principal_key,
                route_class=route_class,
                rate_per_sec=rate_per_sec,
                burst=burst,
                now_seconds=now_seconds,
            )

        emission = 1.0 / max(rate_per_sec, 1)
        burst_tol = burst * emission
        ttl_sec = max(1, math.ceil(burst_tol) + 5)
        key = f"rl:{route_class}:{principal_key}"
        args: list[Any] = [now_seconds, emission, burst_tol, burst, ttl_sec]
        try:
            async with asyncio.timeout(self._timeout_seconds):
                raw = await self._eval_gcra(self._redis, key, args)
            allowed_int, remaining, reset_sec, retry_sec = (int(x) for x in raw)
            return RateLimitDecision(
                allowed=allowed_int == 1,
                limit=burst,
                remaining=remaining,
                reset_seconds=max(1, reset_sec),
                retry_after_seconds=max(0, retry_sec),
                source="redis",
            )
        except Exception as exc:
            self._sha = None
            FEATURE_STORE_ERRORS_TOTAL.labels(impl="rate_limit_redis").inc()
            _logger.warning("redis_rate_limit_fallback", error=type(exc).__name__)
            if self._fail_closed:
                return RateLimitDecision(
                    allowed=False,
                    limit=burst,
                    remaining=0,
                    reset_seconds=1,
                    retry_after_seconds=1,
                    source="memory_fallback",
                )
            return await self._fallback.check(
                principal_key=principal_key,
                route_class=route_class,
                rate_per_sec=rate_per_sec,
                burst=burst,
                now_seconds=now_seconds,
            )
