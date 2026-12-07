"""Resilient Redis async client factory with bounded retries, timeouts, and pool recreation."""

from __future__ import annotations

import asyncio
import contextlib

from redis.asyncio import Redis
from redis.asyncio.retry import Retry
from redis.backoff import ExponentialBackoff
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError

from prahari.settings import Settings


def build_redis_client(
    url: str,
    *,
    socket_timeout_seconds: float = 0.5,
    connect_timeout_seconds: float = 1.0,
    max_retries: int = 1,
) -> Redis:
    """Construct a `redis.asyncio.Redis` client with bounded retries and strict timeouts."""
    bounded_retries = max(0, min(max_retries, 3))
    retry_policy = Retry(
        ExponentialBackoff(cap=0.15, base=0.03),
        retries=bounded_retries,
        supported_errors=(RedisConnectionError, RedisTimeoutError),
    )
    return Redis.from_url(
        url,
        decode_responses=False,
        socket_timeout=max(0.05, socket_timeout_seconds),
        socket_connect_timeout=max(0.1, connect_timeout_seconds),
        health_check_interval=30,
        retry=retry_policy,
        retry_on_timeout=bounded_retries > 0,
    )


def create_redis_client(settings: Settings) -> Redis | None:
    """Build configured Redis client from `Settings`, or `None` if `REDIS_URL` is unset."""
    if settings.REDIS_URL is None:
        return None
    timeout_s = max(0.25, (settings.FEATURE_STORE_TIMEOUT_MS * 4) / 1000.0)
    return build_redis_client(
        settings.REDIS_URL.get_secret_value(),
        socket_timeout_seconds=timeout_s,
        connect_timeout_seconds=max(0.5, timeout_s),
        max_retries=1,
    )


class RedisPoolManager:
    """Manages a live `Redis` client and serialized connection-pool recreation on recovery."""

    def __init__(
        self,
        url: str,
        *,
        socket_timeout_seconds: float = 0.5,
        connect_timeout_seconds: float = 1.0,
        max_retries: int = 1,
    ) -> None:
        self._url = url
        self._socket_timeout = socket_timeout_seconds
        self._connect_timeout = connect_timeout_seconds
        self._max_retries = max_retries
        self._lock = asyncio.Lock()
        self._client: Redis = build_redis_client(
            url,
            socket_timeout_seconds=socket_timeout_seconds,
            connect_timeout_seconds=connect_timeout_seconds,
            max_retries=max_retries,
        )

    @property
    def client(self) -> Redis:
        return self._client

    async def reconnect(self) -> Redis:
        """Close the existing pool and instantiate a fresh Redis client cleanly."""
        async with self._lock:
            old = self._client
            self._client = build_redis_client(
                self._url,
                socket_timeout_seconds=self._socket_timeout,
                connect_timeout_seconds=self._connect_timeout,
                max_retries=self._max_retries,
            )
            with contextlib.suppress(Exception):
                await old.aclose()
            return self._client

    async def aclose(self) -> None:
        async with self._lock:
            await self._client.aclose()
