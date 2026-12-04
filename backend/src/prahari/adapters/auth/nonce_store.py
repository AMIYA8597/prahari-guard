"""Redis-backed nonce store with Postgres fallback."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from redis.asyncio import Redis

from prahari.ports.auth import NonceStore


class ResilientNonceStore:
    """Uses Redis SET NX EX for fast replay detection and falls back to Postgres on failure."""

    def __init__(self, redis_client: Redis | None, fallback: NonceStore) -> None:
        self._redis = redis_client
        self._fallback = fallback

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
                inserted = await self._redis.set(key, "1", ex=ttl_seconds, nx=True)
                return bool(inserted)
            except Exception:
                return await self._fallback.check_and_record(api_client_id, nonce, seen_at, ttl_seconds)
        return await self._fallback.check_and_record(api_client_id, nonce, seen_at, ttl_seconds)
