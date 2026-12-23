"""Redis-backed token & session revocation store with durable fallback and fail-closed outage handling."""

from __future__ import annotations

import asyncio
import hashlib
import re
from uuid import UUID

from redis.asyncio import Redis

from prahari.core.logging import get_logger
from prahari.core.metrics import FEATURE_STORE_ERRORS_TOTAL
from prahari.ports.auth import TokenRevocationStore

_logger = get_logger(__name__)
_VALID_TOKEN_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,256}$")

# Monotonic Lua update: never regress a revoked_usr timestamp backwards on out-of-order writes.
_REVOKE_USER_MAX_LUA = """
local cur = tonumber(redis.call("GET", KEYS[1]))
local incoming = tonumber(ARGV[1])
local ttl = tonumber(ARGV[2])
if incoming == nil or ttl == nil then
    return redis.error_reply("ERR invalid revoke_user args")
end
if cur == nil or incoming > cur then
    redis.call("SET", KEYS[1], tostring(incoming), "EX", math.max(1, math.floor(ttl)))
    return 1
end
redis.call("EXPIRE", KEYS[1], math.max(1, math.floor(ttl)))
return 0
"""

# Monotonic Lua update: never shorten an existing token revocation TTL on duplicate writes.
_MONOTONIC_EXAT_LUA = """
local incoming_exat = tonumber(ARGV[1])
if incoming_exat == nil then
    return redis.error_reply("ERR invalid revoke_token args")
end
local cur_ttl = redis.call("EXPIRETIME", KEYS[1])
if cur_ttl == nil or cur_ttl == -2 or (cur_ttl >= 0 and incoming_exat > cur_ttl) then
    redis.call("SET", KEYS[1], "1", "EXAT", math.max(1, math.floor(incoming_exat)))
    return 1
end
return 0
"""


def validate_token_id(token_id: str) -> str:
    """Validate token revocation identifier format (prevents key injection or empty keys)."""
    if not isinstance(token_id, str) or _VALID_TOKEN_ID_RE.fullmatch(token_id) is None:
        msg = "Invalid token revocation identifier"
        raise ValueError(msg)
    return token_id


def token_fingerprint(raw_token: str, jti: str | None = None) -> str:
    """Derive a stable non-secret revocation identifier for a JWT."""
    if jti and _VALID_TOKEN_ID_RE.fullmatch(f"jti:{jti}") is not None:
        return f"jti:{jti}"
    return f"sha256:{hashlib.sha256(raw_token.encode('utf-8')).hexdigest()}"


class InMemoryTokenRevocationStore:
    """Async-safe in-memory token and per-user session revocation store."""

    def __init__(self) -> None:
        self._tokens: dict[str, float] = {}
        self._users: dict[UUID, float] = {}
        self._lock = asyncio.Lock()

    async def revoke_token(self, token_id: str, expires_at_ts: float) -> None:
        validate_token_id(token_id)
        async with self._lock:
            prev = self._tokens.get(token_id)
            self._tokens[token_id] = max(prev, expires_at_ts) if prev is not None else expires_at_ts

    async def is_token_revoked(self, token_id: str, now_ts: float) -> bool:
        if _VALID_TOKEN_ID_RE.fullmatch(token_id) is None:
            return True
        async with self._lock:
            exp = self._tokens.get(token_id)
            if exp is None:
                return False
            if exp < now_ts:
                self._tokens.pop(token_id, None)
                return False
            return True

    async def revoke_user_sessions(self, user_id: UUID, revoked_at_ts: float) -> None:
        async with self._lock:
            prev = self._users.get(user_id, 0.0)
            self._users[user_id] = max(prev, revoked_at_ts)

    async def user_revoked_before(self, user_id: UUID) -> float | None:
        async with self._lock:
            return self._users.get(user_id)


class ResilientTokenRevocationStore:
    """Redis-backed revocation store with durable Postgres fallback and fail-closed protection."""

    def __init__(
        self,
        redis_client: Redis | None,
        fallback: TokenRevocationStore,
        *,
        timeout_seconds: float = 0.25,
    ) -> None:
        self._redis = redis_client
        self._fallback = fallback
        self._timeout_seconds = max(0.02, timeout_seconds)

    async def revoke_token(self, token_id: str, expires_at_ts: float) -> None:
        validate_token_id(token_id)
        await self._fallback.revoke_token(token_id, expires_at_ts)
        if self._redis is None:
            return
        try:
            exat_ts = max(1, int(expires_at_ts) + 60)
            async with asyncio.timeout(self._timeout_seconds):
                eval_fn = getattr(self._redis, "eval", None)
                if callable(eval_fn):
                    await eval_fn(_MONOTONIC_EXAT_LUA, 1, f"revoked_tok:{token_id}", str(exat_ts))
                else:
                    await self._redis.set(f"revoked_tok:{token_id}", "1", exat=exat_ts)
        except Exception as exc:
            FEATURE_STORE_ERRORS_TOTAL.labels(impl="token_revocation_redis").inc()
            _logger.warning("redis_token_revoke_fallback", exc_type=type(exc).__name__)

    async def is_token_revoked(self, token_id: str, now_ts: float) -> bool:
        if _VALID_TOKEN_ID_RE.fullmatch(token_id) is None:
            _logger.warning("invalid_token_identifier_fail_closed")
            return True

        if self._redis is not None:
            try:
                async with asyncio.timeout(self._timeout_seconds):
                    if bool(await self._redis.exists(f"revoked_tok:{token_id}")):
                        return True
            except Exception as exc:
                FEATURE_STORE_ERRORS_TOTAL.labels(impl="token_revocation_redis").inc()
                _logger.warning("redis_token_check_fallback", exc_type=type(exc).__name__)

        try:
            return await self._fallback.is_token_revoked(token_id, now_ts)
        except Exception as exc:
            FEATURE_STORE_ERRORS_TOTAL.labels(impl="token_revocation_fallback").inc()
            _logger.exception("token_revocation_fail_closed", exc_type=type(exc).__name__)
            return True

    async def revoke_user_sessions(self, user_id: UUID, revoked_at_ts: float) -> None:
        await self._fallback.revoke_user_sessions(user_id, revoked_at_ts)
        if self._redis is None:
            return
        try:
            async with asyncio.timeout(self._timeout_seconds):
                eval_fn = getattr(self._redis, "eval", None)
                if callable(eval_fn):
                    await eval_fn(
                        _REVOKE_USER_MAX_LUA,
                        1,
                        f"revoked_usr:{user_id}",
                        repr(revoked_at_ts),
                        str(86400 * 30),
                    )
                else:
                    await self._redis.set(f"revoked_usr:{user_id}", str(revoked_at_ts), ex=86400 * 30)
        except Exception as exc:
            FEATURE_STORE_ERRORS_TOTAL.labels(impl="token_revocation_redis").inc()
            _logger.warning("redis_user_revoke_fallback", exc_type=type(exc).__name__)

    async def user_revoked_before(self, user_id: UUID) -> float | None:
        remote: float | None = None
        if self._redis is not None:
            try:
                async with asyncio.timeout(self._timeout_seconds):
                    raw = await self._redis.get(f"revoked_usr:{user_id}")
                if raw is not None:
                    remote = float(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
            except Exception as exc:
                FEATURE_STORE_ERRORS_TOTAL.labels(impl="token_revocation_redis").inc()
                _logger.warning("redis_user_check_fallback", exc_type=type(exc).__name__)

        try:
            local = await self._fallback.user_revoked_before(user_id)
        except Exception as exc:
            FEATURE_STORE_ERRORS_TOTAL.labels(impl="token_revocation_fallback").inc()
            _logger.exception("user_revocation_fail_closed", exc_type=type(exc).__name__)
            return float("inf")

        if local is not None and remote is not None:
            return max(local, remote)
        return local if local is not None else remote
