"""Webhook delivery connects only to the IPs vetted by the SSRF check (DNS-rebinding defence)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

import httpcore
import httpx
import pytest

from prahari.adapters.notify import webhook as wh
from prahari.adapters.notify.webhook import (
    PinnedNetworkBackend,
    SsrfBlockedError,
    WebhookDispatch,
    WebhookSender,
    validate_webhook_url,
)
from prahari.core.ids import new_id

PUBLIC_IP = "93.184.216.34"


def test_validate_returns_the_vetted_addresses() -> None:
    ips = validate_webhook_url(
        "https://hooks.example/x", env="prod", resolver=lambda _h: [PUBLIC_IP, PUBLIC_IP]
    )
    assert ips == [PUBLIC_IP]
    assert validate_webhook_url(f"https://{PUBLIC_IP}/x", env="prod") == [PUBLIC_IP]


class _RecordingBackend(httpcore.AsyncNetworkBackend):
    def __init__(self) -> None:
        self.hosts: list[str] = []

    async def connect_tcp(self, host: str, port: int, **_: Any) -> httpcore.AsyncNetworkStream:  # noqa: ARG002  # port is part of the httpcore signature
        self.hosts.append(host)
        raise httpcore.ConnectError("refused")


async def test_backend_dials_pinned_ips_in_order_never_the_hostname() -> None:
    inner = _RecordingBackend()
    backend = PinnedNetworkBackend({"Hooks.Example": ["203.0.113.7", PUBLIC_IP]}, inner=inner)
    with pytest.raises(httpcore.ConnectError):
        await backend.connect_tcp("hooks.example", 443)
    assert inner.hosts == ["203.0.113.7", PUBLIC_IP]


async def test_backend_refuses_a_host_that_was_not_vetted() -> None:
    backend = PinnedNetworkBackend({"hooks.example": [PUBLIC_IP]}, inner=_RecordingBackend())
    with pytest.raises(SsrfBlockedError):
        await backend.connect_tcp("evil.example", 443)


async def test_real_httpx_request_goes_to_the_pinned_ip() -> None:
    """End to end through httpx: the URL names a host that does not resolve, the pin supplies it."""
    received: list[bytes] = []

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        received.append(await reader.readuntil(b"\r\n\r\n"))
        writer.write(b"HTTP/1.1 204 No Content\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    transport = httpx.AsyncHTTPTransport(trust_env=False)
    transport._pool = httpcore.AsyncConnectionPool(
        network_backend=PinnedNetworkBackend({"never-resolves.invalid": ["127.0.0.1"]})
    )
    try:
        async with httpx.AsyncClient(transport=transport) as client:
            resp = await client.post(f"http://never-resolves.invalid:{port}/hook", content=b"{}")
    finally:
        server.close()
        await server.wait_closed()
    assert resp.status_code == 204
    assert b"host: never-resolves.invalid" in received[0].lower()


async def test_sender_builds_its_transport_from_the_vetted_ips(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def fake_pinned(host: str, ips: list[str]) -> httpx.AsyncBaseTransport:
        seen["host"], seen["ips"] = host, ips
        return httpx.MockTransport(lambda _req: httpx.Response(200))

    monkeypatch.setattr(wh, "pinned_transport", fake_pinned)
    sender = WebhookSender(env="prod", resolver=lambda _h: [PUBLIC_IP])
    status = await sender.send(
        WebhookDispatch(
            event_id=new_id(),
            event_type="hold.created",
            created_at=datetime(2026, 12, 13, tzinfo=UTC),
            tenant_code="PRBA",
            data={},
            target_url="https://hooks.example/prahari",
            secret=b"s" * 32,
        )
    )
    assert status == 200
    assert seen == {"host": "hooks.example", "ips": [PUBLIC_IP]}
