"""Outbound bank webhook delivery with SSRF guard and HMAC-SHA256 signing (S10.5)."""

from __future__ import annotations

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

import httpx

from prahari.core.errors import ValidationError

HostResolver = Callable[[str], list[str]]


class SsrfBlockedError(ValidationError):
    """Raised when a webhook destination violates SSRF host/scheme/IP policy."""


def _default_resolve_host(host: str) -> list[str]:
    infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    return [str(info[4][0]) for info in infos]


def _is_forbidden_ip(ip_str: str) -> bool:
    addr = ipaddress.ip_address(ip_str)
    return (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
    )


def validate_webhook_url(
    url: str,
    *,
    env: str,
    resolver: HostResolver | None = None,
) -> None:
    """Enforce HTTPS (HTTP allowed only in dev/test) and block private/loopback/link-local IPs."""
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
        return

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
        validate_webhook_url(dispatch.target_url, env=self._env, resolver=self._resolver)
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

        async with httpx.AsyncClient(timeout=self._timeout, follow_redirects=False) as client:
            resp = await client.post(dispatch.target_url, content=body_bytes, headers=headers)
            if 300 <= resp.status_code < 400:  # noqa: PLR2004
                msg = f"Webhook redirects are forbidden by SSRF policy ({resp.status_code})"
                raise SsrfBlockedError(msg)
            resp.raise_for_status()
            return int(resp.status_code)
