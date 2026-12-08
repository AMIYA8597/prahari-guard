"""Redis-backed nonce pre-filter with an authoritative durable (Postgres) store."""

from __future__ import annotations

import asyncio
from datetime import datetime
from uuid import UUID

from redis.asyncio import Redis

from prahari.ports.auth import NonceStore


class ResilientNonceStore:
    """Replay protection: Redis SET NX EX rejects duplicates fast; the durable store decides acceptance.

    Every accepted nonce is recorded in the durable store, so a replay is still rejected
    when Redis is slow or down (a nonce first seen via Redis is already in the durable
    store). Redis only short-circuits known duplicates without a database round trip.
    """

    def __init__(
        self,
        redis_client: Redis | None,
        fallback: NonceStore,
        *,
        timeout_seconds: float = 0.25,
    ) -> None:
        self._redis = redis_client
        self._durable = fallback
        self._timeout_seconds = max(0.02, timeout_seconds)

    async def check_and_record(
        self,
        api_client_id: UUID,
        nonce: str,
        seen_at: datetime,
        ttl_seconds: int,
    ) -> bool:
        if self._redis is not None:
            key = f"nonce:{api_client_id}:{nonce}"
            try:
                async with asyncio.timeout(self._timeout_seconds):
                    inserted = await self._redis.set(key, "1", ex=ttl_seconds, nx=True)
            except Exception:
                # Redis is only a pre-filter; the durable store decides acceptance.
                inserted = True
            if not inserted:
                return False
        return await self._durable.check_and_record(api_client_id, nonce, seen_at, ttl_seconds)
