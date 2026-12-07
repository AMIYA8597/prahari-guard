"""Trusted reverse-proxy header validation and fail-closed HTTPS enforcement middleware."""

from __future__ import annotations

import ipaddress

from fastapi.responses import ORJSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

_HEALTH_EXEMPT_PATHS: frozenset[str] = frozenset({"/health/live", "/health/ready"})
_ALLOWED_SCHEMES: frozenset[str] = frozenset({"http", "https"})

IpNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network


def _parse_ip(raw: str | None) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    if not raw:
        return None
    cleaned = raw.strip()
    if cleaned.startswith("[") and "]" in cleaned:
        cleaned = cleaned[1 : cleaned.index("]")]
    try:
        return ipaddress.ip_address(cleaned)
    except ValueError:
        return None


def _is_trusted_ip(
    ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address | None,
    trusted_networks: tuple[IpNetwork, ...],
) -> bool:
    if ip_obj is None:
        return False
    return any(ip_obj in net for net in trusted_networks)


def resolve_client_ip_and_scheme(
    request: Request,
    trusted_networks: tuple[IpNetwork, ...],
) -> tuple[str, str]:
    """Resolve client IP and effective scheme, honoring X-Forwarded-* ONLY from trusted proxies."""
    peer_raw = request.client.host if request.client is not None else None
    peer_ip = _parse_ip(peer_raw)
    scheme = request.url.scheme.lower()
    if scheme not in _ALLOWED_SCHEMES:
        scheme = "http"

    if not _is_trusted_ip(peer_ip, trusted_networks):
        return (str(peer_ip) if peer_ip is not None else (peer_raw or "unknown")), scheme

    xff = request.headers.get("X-Forwarded-For", "")
    resolved_ip: str = str(peer_ip)
    if xff:
        hops = [part.strip() for part in xff.split(",") if part.strip()]
        for hop in reversed(hops):
            hop_ip = _parse_ip(hop)
            if hop_ip is None:
                continue
            if not _is_trusted_ip(hop_ip, trusted_networks):
                resolved_ip = str(hop_ip)
                break

    xfp = request.headers.get("X-Forwarded-Proto", "")
    if xfp:
        candidate = xfp.split(",", 1)[0].strip().lower()
        if candidate in _ALLOWED_SCHEMES:
            scheme = candidate

    return resolved_ip, scheme


class TrustedProxyAndHttpsMiddleware(BaseHTTPMiddleware):
    """Populate trusted client IP/scheme and enforce HTTPS when enabled."""

    def __init__(
        self,
        app: object,
        *,
        enforce_https: bool,
        trusted_networks: tuple[IpNetwork, ...],
    ) -> None:
        super().__init__(app)  # type: ignore[arg-type]  # Starlette ASGIApp protocol typing
        self._enforce_https = enforce_https
        self._trusted_networks = trusted_networks

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        client_ip, effective_scheme = resolve_client_ip_and_scheme(request, self._trusted_networks)
        request.state.client_ip = client_ip
        request.state.effective_scheme = effective_scheme

        if (
            self._enforce_https
            and effective_scheme != "https"
            and request.url.path not in _HEALTH_EXEMPT_PATHS
        ):
            return ORJSONResponse(
                status_code=403,
                media_type="application/problem+json",
                content={
                    "type": "urn:prahari:problem:https_required",
                    "title": "Forbidden",
                    "status": 403,
                    "detail": "HTTPS is required in production",
                },
            )
        return await call_next(request)
