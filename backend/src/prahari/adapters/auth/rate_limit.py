"""GCRA rate limiter (Redis Lua + single-instance in-memory fallback) per Section S9.16."""

from __future__ import annotations

import asyncio
import math
from typing import Any

from redis.asyncio import Redis

from prahari.ports.auth import RateLimitDecision

_GCRA_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local emission = tonumber(ARGV[2])
local burst_tol = tonumber(ARGV[3])
local burst_cap = tonumber(ARGV[4])
local ttl_sec = tonumber(ARGV[5])

local raw = redis.call('GET', key)
local tat = now
if raw then
  tat = tonumber(raw)
end
local new_tat = math.max(tat, now) + emission
local diff = new_tat - now
if diff > burst_tol then
  local retry_after = math.ceil(diff - burst_tol)
  local reset_after = math.ceil(math.max(0, tat - now))
  return {0, 0, reset_after, retry_after}
end
redis.call('SET', key, tostring(new_tat), 'EX', ttl_sec)
local used = diff / emission
local remaining = math.max(0, math.floor(burst_cap - used + 1e-9))
local reset_after = math.ceil(diff)
return {1, remaining, reset_after, 0}
"""


class InMemoryGcraRateLimiter:
    """Thread/async-safe GCRA rate limiter for tests and single-instance fallback."""

    def __init__(self) -> None:
        self._tats: dict[str, float] = {}
        self._lock = asyncio.Lock()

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
                )
            self._tats[key] = new_tat
            remaining = max(0, math.floor(burst - (diff / emission) + 1e-9))
            reset_after = max(1, math.ceil(diff))
            return RateLimitDecision(
                allowed=True,
                limit=burst,
                remaining=remaining,
                reset_seconds=reset_after,
                retry_after_seconds=0,
            )


class RedisGcraRateLimiter:
    """Redis Lua GCRA rate limiter with transparent in-memory fallback."""

    def __init__(self, redis_client: Redis | None, fallback: InMemoryGcraRateLimiter) -> None:
        self._redis = redis_client
        self._fallback = fallback
        self._sha: str | None = None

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
            if self._sha is None:
                self._sha = str(await self._redis.script_load(_GCRA_LUA))
            raw = await self._redis.evalsha(self._sha, 1, key, *args)
            allowed_int, remaining, reset_sec, retry_sec = (int(x) for x in raw)
            return RateLimitDecision(
                allowed=allowed_int == 1,
                limit=burst,
                remaining=remaining,
                reset_seconds=max(1, reset_sec),
                retry_after_seconds=max(0, retry_sec),
            )
        except Exception:
            self._sha = None
            return await self._fallback.check(
                principal_key=principal_key,
                route_class=route_class,
                rate_per_sec=rate_per_sec,
                burst=burst,
                now_seconds=now_seconds,
            )
