"""Authentication (Supabase JWT + HMAC API keys), RBAC dependencies, and tenant UoW."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import ipaddress
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Any
from urllib.parse import parse_qsl, urlencode
from uuid import UUID

import httpx
import jwt
from fastapi import Depends, Request
from jwt import PyJWK
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from prahari.adapters.auth.nonce_store import ResilientNonceStore
from prahari.adapters.auth.rate_limit import InMemoryGcraRateLimiter, RedisGcraRateLimiter
from prahari.adapters.db.engine import create_db_engine
from prahari.adapters.db.repositories.auth_repo import PostgresAuthRepository, PostgresNonceStore
from prahari.adapters.db.uow import tenant_tx
from prahari.core.clock import Clock, SystemClock
from prahari.core.crypto import AesGcmKeyring, constant_time_eq
from prahari.core.errors import ForbiddenError, RateLimitedError, UnauthenticatedError
from prahari.core.logging import bind_log_context
from prahari.core.metrics import RATE_LIMITED_TOTAL
from prahari.domain.authz import Permission, Principal, permissions_for_roles
from prahari.domain.enums import ApiClientStatus
from prahari.ports.auth import ApiClientAuthRecord, AuthRepository, NonceStore, RateLimiter
from prahari.settings import Settings

_API_KEY_RE = re.compile(r"^(prk_(?:live|test)_[a-z0-9]{8})_[A-Za-z0-9]{32}$")
_NONCE_RE = re.compile(r"^[A-Za-z0-9_\-]{16,64}$")
_CLOCK_SKEW_SECONDS = 300
_NONCE_TTL_SECONDS = 600
_JWKS_CACHE_TTL_SECONDS = 600
_JWT_LEEWAY_SECONDS = 30


@dataclass(frozen=True)
class CanonicalRequest:
    method: str
    path: str
    query: str
    timestamp: str
    nonce: str
    raw_body: bytes


def canonical_query_string(raw_query: str) -> str:
    """Sort query parameters deterministically for HMAC request signing."""
    if not raw_query:
        return ""
    pairs = parse_qsl(raw_query, keep_blank_values=True)
    pairs.sort(key=lambda item: (item[0], item[1]))
    return urlencode(pairs)


def canonical_request_string(req: CanonicalRequest) -> str:
    """Build canonical signing string per Section S9.18."""
    body_hash = hashlib.sha256(req.raw_body).hexdigest()
    return "\n".join(
        [
            req.method.upper(),
            req.path,
            canonical_query_string(req.query),
            req.timestamp,
            req.nonce,
            body_hash,
        ]
    )


def sign_canonical(signing_secret: bytes, canonical: str) -> str:
    """Compute lowercase hex HMAC-SHA256 signature over canonical string."""
    return hmac.new(signing_secret, canonical.encode("utf-8"), "sha256").hexdigest()


class JwksVerifier:
    """Verifies Supabase JWTs using cached JWKS keys (or optional HS256 fallback)."""

    def __init__(
        self,
        settings: Settings,
        *,
        clock: Clock,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._settings = settings
        self._clock = clock
        self._http = http_client
        self._keys: dict[str, Any] = {}
        self._fetched_at: datetime | None = None
        self._lock = asyncio.Lock()

    async def _fetch_jwks(self) -> dict[str, Any]:
        url = self._settings.effective_jwks_url
        if self._http is not None:
            resp = await self._http.get(url, timeout=5.0)
            resp.raise_for_status()
            data = resp.json()
        else:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.get(url)
                resp.raise_for_status()
                data = resp.json()
        keys_list = data.get("keys", [])
        parsed: dict[str, Any] = {}
        for jwk_dict in keys_list:
            kid = jwk_dict.get("kid")
            if isinstance(kid, str) and kid:
                parsed[kid] = PyJWK.from_dict(jwk_dict).key
        return parsed

    async def _get_key(self, kid: str) -> Any | None:
        now = self._clock.now()
        cache_stale = (
            self._fetched_at is None or (now - self._fetched_at).total_seconds() >= _JWKS_CACHE_TTL_SECONDS
        )
        if not cache_stale and kid in self._keys:
            return self._keys[kid]

        async with self._lock:
            now = self._clock.now()
            cache_stale = (
                self._fetched_at is None
                or (now - self._fetched_at).total_seconds() >= _JWKS_CACHE_TTL_SECONDS
            )
            if cache_stale or kid not in self._keys:
                self._keys = await self._fetch_jwks()
                self._fetched_at = now
            return self._keys.get(kid)

    async def verify(self, token: str) -> dict[str, Any]:
        """Validate JWT signature, algorithm allowlist, iss, aud, exp, and nbf."""
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as exc:
            msg = "Invalid JWT header"
            raise UnauthenticatedError(msg) from exc

        alg = header.get("alg")
        allowed_algs = ["RS256", "ES256"]
        hs_secret = (
            self._settings.SUPABASE_JWT_SECRET.get_secret_value()
            if self._settings.SUPABASE_JWT_SECRET is not None
            else None
        )
        if hs_secret is not None:
            allowed_algs.append("HS256")

        if not isinstance(alg, str) or alg not in allowed_algs:
            msg = "Disallowed JWT signing algorithm"
            raise UnauthenticatedError(msg)

        key: Any
        if alg == "HS256":
            key = hs_secret
        else:
            kid = header.get("kid")
            if not isinstance(kid, str) or not kid:
                msg = "JWT missing key id (kid)"
                raise UnauthenticatedError(msg)
            try:
                key = await self._get_key(kid)
            except Exception as exc:
                msg = "Failed to retrieve JWKS keys"
                raise UnauthenticatedError(msg) from exc
            if key is None:
                msg = "Unknown JWT signing key"
                raise UnauthenticatedError(msg)

        try:
            claims = jwt.decode(
                token,
                key=key,
                algorithms=[alg],
                audience=self._settings.SUPABASE_JWT_AUDIENCE,
                issuer=self._settings.effective_jwt_issuer,
                options={
                    "require": ["sub", "exp", "iss", "aud"],
                    "verify_exp": False,
                    "verify_nbf": False,
                },
            )
        except jwt.PyJWTError as exc:
            msg = "Invalid JWT"
            raise UnauthenticatedError(msg) from exc

        now_ts = self._clock.now().timestamp()
        exp_val = claims.get("exp")
        if not isinstance(exp_val, int | float) or now_ts > float(exp_val) + _JWT_LEEWAY_SECONDS:
            msg = "Expired JWT"
            raise UnauthenticatedError(msg)
        nbf_val = claims.get("nbf")
        if nbf_val is not None and (
            not isinstance(nbf_val, int | float) or now_ts + _JWT_LEEWAY_SECONDS < float(nbf_val)
        ):
            msg = "JWT not yet valid"
            raise UnauthenticatedError(msg)
        return dict(claims)


def get_clock(request: Request) -> Clock:
    clk: Clock | None = getattr(request.app.state, "clock", None)
    if clk is None:
        clk = SystemClock()
        request.app.state.clock = clk
    return clk


def get_db_engine(request: Request) -> AsyncEngine:
    engine: AsyncEngine | None = getattr(request.app.state, "db_engine", None)
    if engine is None:
        settings: Settings = request.app.state.settings
        engine = create_db_engine(settings)
        request.app.state.db_engine = engine
    return engine


def get_auth_repo(request: Request) -> AuthRepository:
    repo: AuthRepository | None = getattr(request.app.state, "auth_repo", None)
    if repo is None:
        repo = PostgresAuthRepository(get_db_engine(request))
        request.app.state.auth_repo = repo
    return repo


def get_nonce_store(request: Request) -> NonceStore:
    store: NonceStore | None = getattr(request.app.state, "nonce_store", None)
    if store is None:
        redis_client = getattr(request.app.state, "redis", None)
        fallback = PostgresNonceStore(get_db_engine(request))
        store = ResilientNonceStore(redis_client, fallback)
        request.app.state.nonce_store = store
    return store


def get_rate_limiter(request: Request) -> RateLimiter:
    limiter: RateLimiter | None = getattr(request.app.state, "rate_limiter", None)
    if limiter is None:
        redis_client = getattr(request.app.state, "redis", None)
        limiter = RedisGcraRateLimiter(redis_client, InMemoryGcraRateLimiter())
        request.app.state.rate_limiter = limiter
    return limiter


def get_jwks_verifier(request: Request) -> JwksVerifier:
    verifier: JwksVerifier | None = getattr(request.app.state, "jwks_verifier", None)
    if verifier is None:
        settings: Settings = request.app.state.settings
        http_client = getattr(request.app.state, "jwks_http_client", None)
        verifier = JwksVerifier(settings, clock=get_clock(request), http_client=http_client)
        request.app.state.jwks_verifier = verifier
    return verifier


def _route_class_and_limit(request: Request, settings: Settings) -> tuple[str, int, int]:
    path = request.url.path
    if path == "/v1/payments/score":
        rate = settings.RATE_LIMIT_SCORE_PER_SEC
        return "score", rate, rate * 2
    if path.startswith(("/v1/transactions", "/v1/customers", "/v1/accounts", "/v1/liquidity-events")):
        rate = max(settings.RATE_LIMIT_DEFAULT_PER_SEC, settings.RATE_LIMIT_SCORE_PER_SEC // 2)
        return "ingest", rate, rate * 2
    rate = settings.RATE_LIMIT_DEFAULT_PER_SEC
    return "default", rate, rate * 2


def _check_allowed_ip(request: Request, allowed_ips: tuple[str, ...]) -> None:
    if not allowed_ips:
        return
    client_host = request.client.host if request.client else ""
    try:
        addr = ipaddress.ip_address(client_host)
        allowed = any(addr in ipaddress.ip_network(cidr, strict=False) for cidr in allowed_ips)
    except ValueError:
        allowed = False
    if not allowed:
        msg = "Client IP not permitted for API key"
        raise UnauthenticatedError(msg)


def _extract_signing_headers(request: Request, now: datetime) -> tuple[str, str, str]:
    ts_raw = request.headers.get("X-Prahari-Timestamp", "").strip()
    nonce = request.headers.get("X-Prahari-Nonce", "").strip()
    sig = request.headers.get("X-Prahari-Signature", "").strip().lower()
    if not ts_raw or not nonce or not sig:
        msg = "Missing request signing headers"
        raise UnauthenticatedError(msg)
    try:
        ts_val = int(ts_raw)
    except ValueError as exc:
        msg = "Invalid X-Prahari-Timestamp"
        raise UnauthenticatedError(msg) from exc
    if abs(int(now.timestamp()) - ts_val) > _CLOCK_SKEW_SECONDS:
        msg = "Request timestamp outside allowed clock-skew window"
        raise UnauthenticatedError(msg)
    if _NONCE_RE.fullmatch(nonce) is None:
        msg = "Invalid X-Prahari-Nonce format"
        raise UnauthenticatedError(msg)
    return ts_raw, nonce, sig


async def _lookup_and_check_api_key(
    request: Request,
    token: str,
    settings: Settings,
    auth_repo: AuthRepository,
) -> tuple[str, ApiClientAuthRecord]:
    match = _API_KEY_RE.fullmatch(token)
    if match is None:
        msg = "Malformed API key"
        raise UnauthenticatedError(msg)
    prefix = match.group(1)
    record = await auth_repo.api_client_by_prefix(prefix)
    if record is None:
        msg = "Unknown API key"
        raise UnauthenticatedError(msg)

    expected_hash = hmac.new(settings.api_key_pepper_bytes, token.encode("utf-8"), "sha256").digest()
    if not constant_time_eq(expected_hash, record.key_hash):
        msg = "Invalid API key"
        raise UnauthenticatedError(msg)
    if record.status is not ApiClientStatus.ACTIVE:
        msg = "API key revoked"
        raise UnauthenticatedError(msg)
    _check_allowed_ip(request, record.allowed_ips)
    return prefix, record


async def _authenticate_machine(request: Request, token: str) -> Principal:
    settings: Settings = request.app.state.settings
    clock = get_clock(request)
    auth_repo = get_auth_repo(request)
    nonce_store = get_nonce_store(request)

    prefix, record = await _lookup_and_check_api_key(request, token, settings, auth_repo)
    now = clock.now()
    ts_raw, nonce, sig = _extract_signing_headers(request, now)

    keyring = AesGcmKeyring(settings.pii_keys, settings.PII_ACTIVE_KID)
    signing_secret = keyring.decrypt(record.signing_secret_enc)
    canonical = canonical_request_string(
        CanonicalRequest(
            method=request.method,
            path=request.url.path,
            query=request.url.query,
            timestamp=ts_raw,
            nonce=nonce,
            raw_body=await request.body(),
        )
    )
    if not constant_time_eq(sig, sign_canonical(signing_secret, canonical)):
        msg = "Invalid request signature"
        raise UnauthenticatedError(msg)

    if not await nonce_store.check_and_record(record.id, nonce, now, _NONCE_TTL_SECONDS):
        msg = "Replayed request nonce"
        raise UnauthenticatedError(msg)

    return Principal(
        kind="API_CLIENT",
        principal_id=f"api_client:{record.id}",
        tenant_id=record.tenant_id,
        tenant_code=record.tenant_code,
        tenant_kind=record.tenant_kind,
        roles=frozenset(),
        permissions=frozenset(record.scopes),
        display_name=prefix,
        api_client_id=record.id,
    )


async def _authenticate_human(
    request: Request,
    token: str,
    *,
    verifier: JwksVerifier,
    auth_repo: AuthRepository,
) -> Principal:
    claims = await verifier.verify(token)
    try:
        user_id = UUID(str(claims["sub"]))
    except (KeyError, ValueError) as exc:
        msg = "JWT missing valid sub UUID"
        raise UnauthenticatedError(msg) from exc

    memberships = await auth_repo.memberships_for_user(user_id)
    if not memberships:
        msg = "User has no active tenant memberships"
        raise ForbiddenError(msg)

    by_tenant: dict[str, list[Any]] = {}
    for m in memberships:
        by_tenant.setdefault(m.tenant_code, []).append(m)

    requested_tenant = request.headers.get("X-Prahari-Tenant", "").strip().upper()
    if requested_tenant:
        selected = by_tenant.get(requested_tenant)
        if not selected:
            msg = "User has no active membership in requested tenant"
            raise ForbiddenError(msg)
    elif len(by_tenant) == 1:
        selected = next(iter(by_tenant.values()))
    else:
        msg = "X-Prahari-Tenant header is required for multi-tenant users"
        raise ForbiddenError(msg)

    first = selected[0]
    roles = frozenset(m.role for m in selected)
    perms = frozenset(p.value for p in permissions_for_roles(roles))
    return Principal(
        kind="USER",
        principal_id=f"user:{user_id}",
        tenant_id=first.tenant_id,
        tenant_code=first.tenant_code,
        tenant_kind=first.tenant_kind,
        roles=roles,
        permissions=perms,
        display_name=first.display_name,
        user_id=user_id,
    )


async def current_principal(request: Request) -> Principal:
    """Authenticate human JWT or signed API key, enforce rate limit, and bind log context."""
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        msg = "Missing Bearer authorization token"
        raise UnauthenticatedError(msg)
    token = auth_header[len("Bearer ") :].strip()
    if not token:
        msg = "Empty Bearer authorization token"
        raise UnauthenticatedError(msg)

    settings: Settings = request.app.state.settings
    clock = get_clock(request)

    if token.startswith("prk_"):
        principal = await _authenticate_machine(request, token)
    else:
        principal = await _authenticate_human(
            request,
            token,
            verifier=get_jwks_verifier(request),
            auth_repo=get_auth_repo(request),
        )

    route_class, rate_per_sec, burst = _route_class_and_limit(request, settings)
    limiter = get_rate_limiter(request)
    rl = await limiter.check(
        principal_key=principal.principal_id,
        route_class=route_class,
        rate_per_sec=rate_per_sec,
        burst=burst,
        now_seconds=clock.now().timestamp(),
    )
    request.state.rate_limit_headers = {
        "RateLimit-Limit": str(rl.limit),
        "RateLimit-Remaining": str(rl.remaining),
        "RateLimit-Reset": str(rl.reset_seconds),
    }
    if not rl.allowed:
        RATE_LIMITED_TOTAL.inc()
        headers = {
            **request.state.rate_limit_headers,
            "Retry-After": str(rl.retry_after_seconds),
        }
        msg = "Rate limit exceeded"
        raise RateLimitedError(msg, headers=headers)

    bind_log_context(tenant_code=principal.tenant_code, principal_type=principal.kind)
    return principal


CurrentPrincipal = Annotated[Principal, Depends(current_principal)]


def require(*permissions: Permission) -> Callable[[CurrentPrincipal, Request], Awaitable[Principal]]:
    """Return a FastAPI dependency requiring all listed permissions on the authenticated Principal."""

    async def _check(principal: CurrentPrincipal, request: Request) -> Principal:
        settings: Settings = request.app.state.settings
        for perm in permissions:
            if not principal.has_permission(perm, env=settings.ENV):
                msg = f"Missing required permission: {perm.value}"
                raise ForbiddenError(msg)
        return principal

    return _check


async def tenant_uow(request: Request, principal: CurrentPrincipal) -> AsyncIterator[AsyncConnection]:
    """Yield a Postgres AsyncConnection scoped via tenant_tx(principal.tenant_id)."""
    engine = get_db_engine(request)
    async with tenant_tx(engine, principal.tenant_id) as conn:
        yield conn
