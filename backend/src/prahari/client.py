"""HMAC-signed Python HTTP client matching Section S9.18 canonicalisation."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from types import TracebackType
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit

import httpx

from prahari.core.clock import Clock, SystemClock


def _canonical_query(query: str) -> str:
    if not query:
        return ""
    pairs = parse_qsl(query, keep_blank_values=True)
    pairs.sort(key=lambda item: (item[0], item[1]))
    return urlencode(pairs)


@dataclass(frozen=True)
class SignedRequestInput:
    api_key: str
    signing_secret: bytes
    method: str
    url_or_path: str
    raw_body: bytes = b""
    timestamp: int | None = None
    nonce: str | None = None
    idempotency_key: str | None = None
    clock: Clock | None = None


def build_signed_headers(spec: SignedRequestInput) -> dict[str, str]:
    """Compute Authorization and X-Prahari-* request signing headers."""
    parts = urlsplit(spec.url_or_path)
    ts_str = str(
        spec.timestamp if spec.timestamp is not None else int((spec.clock or SystemClock()).now().timestamp())
    )
    nonce_str = spec.nonce or secrets.token_urlsafe(24)
    body_hash = hashlib.sha256(spec.raw_body).hexdigest()
    canonical = "\n".join(
        [
            spec.method.upper(),
            parts.path,
            _canonical_query(parts.query),
            ts_str,
            nonce_str,
            body_hash,
        ]
    )
    signature = hmac.new(spec.signing_secret, canonical.encode("utf-8"), "sha256").hexdigest()
    headers = {
        "Authorization": f"Bearer {spec.api_key}",
        "X-Prahari-Timestamp": ts_str,
        "X-Prahari-Nonce": nonce_str,
        "X-Prahari-Signature": signature,
    }
    if spec.idempotency_key is not None:
        headers["Idempotency-Key"] = spec.idempotency_key
    return headers


class SignedClient:
    """Async httpx wrapper that signs every outgoing request per Section S9.18."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        signing_secret: bytes,
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Clock | None = None,
    ) -> None:
        self._api_key = api_key
        self._signing_secret = signing_secret
        self._clock = clock or SystemClock()
        self._client = httpx.AsyncClient(base_url=base_url, transport=transport, timeout=10.0)

    async def __aenter__(self) -> SignedClient:
        await self._client.__aenter__()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        await self._client.__aexit__(exc_type, exc_val, exc_tb)

    async def request(
        self,
        method: str,
        path: str,
        *,
        json_body: Any = None,
        idempotency_key: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        req = self._client.build_request(method, path, json=json_body)
        signed = build_signed_headers(
            SignedRequestInput(
                api_key=self._api_key,
                signing_secret=self._signing_secret,
                method=method,
                url_or_path=str(req.url),
                raw_body=req.content,
                idempotency_key=idempotency_key,
                clock=self._clock,
            )
        )
        for k, v in signed.items():
            req.headers[k] = v
        if headers:
            for k, v in headers.items():
                req.headers[k] = v
        return await self._client.send(req)

    async def get(self, path: str, **kwargs: Any) -> httpx.Response:
        return await self.request("GET", path, **kwargs)

    async def post(self, path: str, **kwargs: Any) -> httpx.Response:
        return await self.request("POST", path, **kwargs)

    async def put(self, path: str, **kwargs: Any) -> httpx.Response:
        return await self.request("PUT", path, **kwargs)
