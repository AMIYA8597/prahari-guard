"""Outbound bank webhook delivery with SSRF guard and HMAC-SHA256 signing (S10.5)."""

from __future__ import annotations

import asyncio
import hmac
import ipaddress
import json
import socket
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import urlparse
from uuid import UUID

import httpcore
import httpx
from pydantic import SecretStr

from prahari.core.errors import ValidationError

HostResolver = Callable[[str], list[str]]


class SsrfBlockedError(ValidationError):
    """Raised when a webhook destination violates SSRF host/scheme/IP policy."""


def _default_resolve_host(host: str) -> list[str]:
    infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    return [str(info[4][0]) for info in infos]


def _is_forbidden_ip(ip_str: str) -> bool:
    addr = ipaddress.ip_address(ip_str)
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped  # ::ffff:10.0.0.1 must be judged as 10.0.0.1
    # Allow-list rather than deny-list: anything not globally routable is refused, which also
    # covers ranges the individual flags miss, such as carrier-grade NAT 100.64.0.0/10.
    return not addr.is_global or addr.is_multicast


def validate_webhook_url(
    url: str,
    *,
    env: str,
    resolver: HostResolver | None = None,
) -> list[str]:
    """Enforce HTTPS (HTTP allowed only in dev/test) and block private/loopback/link-local IPs.

    Returns the vetted IP addresses. The sender connects only to these (DNS pinning), so a
    host that re-resolves to a private address between this check and the connect (DNS
    rebinding) cannot redirect the request.
    """
    parsed = urlparse(url)
    allowed_schemes = {"https", "http"} if env in ("dev", "test") else {"https"}
    if parsed.scheme not in allowed_schemes or not parsed.hostname:
        msg = f"Webhook URL scheme or host not permitted in ENV={env}: {url!r}"
        raise SsrfBlockedError(msg)

    hostname = parsed.hostname.strip().lower()
    if hostname in {"localhost", "ip6-localhost"}:
        msg = f"Webhook target resolves to blocked local host: {hostname!r}"
        raise SsrfBlockedError(msg)

    try:
        ipaddress.ip_address(hostname)
    except ValueError:
        pass
    else:
        if _is_forbidden_ip(hostname):
            msg = f"Webhook target IP is forbidden by SSRF policy: {hostname!r}"
            raise SsrfBlockedError(msg)
        return [hostname]

    resolve_fn = resolver or _default_resolve_host
    try:
        resolved_ips = resolve_fn(hostname)
    except OSError as exc:
        msg = f"Cannot resolve webhook host {hostname!r}"
        raise SsrfBlockedError(msg) from exc

    if not resolved_ips:
        msg = f"No addresses resolved for webhook host {hostname!r}"
        raise SsrfBlockedError(msg)
    for ip_str in resolved_ips:
        if _is_forbidden_ip(ip_str):
            msg = f"Webhook host {hostname!r} resolved to forbidden IP {ip_str!r}"
            raise SsrfBlockedError(msg)
    return list(dict.fromkeys(resolved_ips))


class PinnedNetworkBackend(httpcore.AsyncNetworkBackend):
    """Network backend that connects to pre-vetted IPs instead of re-resolving the hostname.

    httpcore passes the origin hostname to `connect_tcp` and, separately, to `start_tls` as the
    SNI / certificate-verification name, so only the TCP destination changes here: TLS is still
    verified against the real hostname. A hostname without a pinned entry is refused.
    """

    def __init__(self, pinned: dict[str, list[str]], inner: httpcore.AsyncNetworkBackend | None = None):
        self._pinned = {host.lower(): ips for host, ips in pinned.items()}
        self._inner = inner or httpcore.AnyIOBackend()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,  # noqa: ASYNC109  # signature fixed by httpcore
        local_address: str | None = None,
        socket_options: Any = None,
    ) -> httpcore.AsyncNetworkStream:
        ips = self._pinned.get(host.lower())
        if not ips:
            msg = f"Webhook host {host!r} was not vetted by the SSRF check"
            raise SsrfBlockedError(msg)
        last_exc: Exception | None = None
        for ip in ips:
            try:
                return await self._inner.connect_tcp(
                    ip, port, timeout=timeout, local_address=local_address, socket_options=socket_options
                )
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                last_exc = exc
        if last_exc is None:
            raise SsrfBlockedError
        raise last_exc

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


def pinned_transport(host: str, ips: list[str]) -> httpx.AsyncHTTPTransport:
    """An httpx transport whose connections go only to `ips` for `host` (no proxies, no env)."""
    transport = httpx.AsyncHTTPTransport(trust_env=False)
    # httpx exposes no public hook for a network backend; swap the pool for an equivalent one
    # that carries it (same verified SSL context, HTTP/1.1 only, no proxy).
    transport._pool = httpcore.AsyncConnectionPool(
        ssl_context=httpx.create_ssl_context(trust_env=False),
        http1=True,
        http2=False,
        network_backend=PinnedNetworkBackend({host: ips}),
    )
    return transport


def sign_webhook_payload(*, secret: bytes, timestamp_unix: int, body_bytes: bytes) -> str:
    """Compute `t=<unix>,v1=<hex>` signature header per S10.5."""
    signed_input = f"{timestamp_unix}.".encode() + body_bytes
    digest = hmac.new(secret, signed_input, "sha256").hexdigest()
    return f"t={timestamp_unix},v1={digest}"


@dataclass(frozen=True, slots=True)
class WebhookDispatch:
    """Signed outbound webhook request descriptor."""

    event_id: UUID
    event_type: str
    created_at: datetime
    tenant_code: str
    data: dict[str, Any]
    target_url: str
    secret: bytes


class WebhookSender:
    """Delivers signed S10.5 webhooks over httpx with SSRF pre-flight check."""

    def __init__(
        self,
        *,
        env: str,
        http_client: httpx.AsyncClient | None = None,
        resolver: HostResolver | None = None,
        timeout_seconds: float = 5.0,
    ) -> None:
        self._env = env
        self._client = http_client
        self._resolver = resolver
        self._timeout = timeout_seconds

    async def send(self, dispatch: WebhookDispatch) -> int:
        """Validate target URL against SSRF rules, sign body, and POST."""
        # DNS resolution is blocking; keep it off the event loop (R18).
        vetted_ips = await asyncio.to_thread(
            validate_webhook_url, dispatch.target_url, env=self._env, resolver=self._resolver
        )
        body_obj = {
            "id": str(dispatch.event_id),
            "type": dispatch.event_type,
            "created_at": dispatch.created_at.isoformat(),
            "tenant_code": dispatch.tenant_code,
            "data": dispatch.data,
        }
        body_bytes = json.dumps(body_obj, separators=(",", ":"), sort_keys=True).encode("utf-8")
        ts_unix = int(dispatch.created_at.timestamp())
        sig = sign_webhook_payload(
            secret=dispatch.secret,
            timestamp_unix=ts_unix,
            body_bytes=body_bytes,
        )
        headers = {
            "Content-Type": "application/json",
            "X-Prahari-Webhook-Signature": sig,
        }
        if self._client is not None:
            resp = await self._client.post(
                dispatch.target_url, content=body_bytes, headers=headers, follow_redirects=False
            )
            if 300 <= resp.status_code < 400:  # noqa: PLR2004
                msg = f"Webhook redirects are forbidden by SSRF policy ({resp.status_code})"
                raise SsrfBlockedError(msg)
            resp.raise_for_status()
            return int(resp.status_code)

        host = urlparse(dispatch.target_url).hostname or ""
        async with httpx.AsyncClient(
            timeout=self._timeout,
            follow_redirects=False,
            trust_env=False,
            transport=pinned_transport(host, vetted_ips),
        ) as client:
            resp = await client.post(dispatch.target_url, content=body_bytes, headers=headers)
            if 300 <= resp.status_code < 400:  # noqa: PLR2004
                msg = f"Webhook redirects are forbidden by SSRF policy ({resp.status_code})"
                raise SsrfBlockedError(msg)
            resp.raise_for_status()
            return int(resp.status_code)


_MIN_WEBHOOK_SECRET_BYTES = 32


def parse_webhook_endpoints(raw: SecretStr | None) -> dict[UUID, tuple[str, str, bytes]]:
    """Parse WEBHOOK_ENDPOINTS_JSON into {tenant_id: (tenant_code, url, secret)}.

    Invalid configuration fails at startup rather than silently dropping deliveries.
    The URL itself is SSRF-checked on every send, after DNS resolution.
    """
    if raw is None or not raw.get_secret_value().strip():
        return {}
    try:
        items = json.loads(raw.get_secret_value())
    except json.JSONDecodeError as exc:
        msg = "WEBHOOK_ENDPOINTS_JSON is not valid JSON"
        raise ValueError(msg) from exc
    if not isinstance(items, list):
        msg = "WEBHOOK_ENDPOINTS_JSON must be a JSON list"
        raise ValueError(msg)  # noqa: TRY004  # config error surfaced as ValueError at startup
    out: dict[UUID, tuple[str, str, bytes]] = {}
    for item in items:
        if not isinstance(item, dict):
            msg = "Each webhook endpoint must be a JSON object"
            raise ValueError(msg)  # noqa: TRY004  # config error surfaced as ValueError at startup
        try:
            tenant_id = UUID(str(item["tenant_id"]))
            code = str(item["tenant_code"]).strip()
            url = str(item["url"]).strip()
            secret = bytes.fromhex(str(item["secret_hex"]))
        except (KeyError, ValueError) as exc:
            msg = "Webhook endpoint needs tenant_id (UUID), tenant_code, url and secret_hex (hex)"
            raise ValueError(msg) from exc
        if not code or not url:
            msg = f"Webhook endpoint for tenant {tenant_id} has an empty tenant_code or url"
            raise ValueError(msg)
        if len(secret) < _MIN_WEBHOOK_SECRET_BYTES:
            msg = f"Webhook secret for tenant {tenant_id} must be at least {_MIN_WEBHOOK_SECRET_BYTES} bytes"
            raise ValueError(msg)
        if tenant_id in out:
            msg = f"Duplicate webhook endpoint for tenant {tenant_id}"
            raise ValueError(msg)
        out[tenant_id] = (code, url, secret)
    return out
