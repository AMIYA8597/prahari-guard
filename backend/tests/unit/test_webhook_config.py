"""Webhook endpoints come only from server configuration (P0 item 6, P1 item 12)."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest
from pydantic import SecretStr

from prahari.adapters.notify.webhook import (
    SsrfBlockedError,
    WebhookDispatch,
    parse_webhook_endpoints,
    validate_webhook_url,
)
from prahari.core.clock import FrozenClock
from prahari.core.ids import new_id
from prahari.domain.enums import JobStatus
from prahari.ports.workers import JobRecord
from prahari.workers.handlers.builtin import WorkerDeps, build_default_handlers

NOW = datetime(2026, 12, 5, 10, 0, tzinfo=UTC)


class _RecordingSender:
    def __init__(self) -> None:
        self.sent: list[WebhookDispatch] = []

    async def send(self, dispatch: WebhookDispatch) -> int:
        self.sent.append(dispatch)
        return 200


def _job(tenant_id: Any, payload: dict[str, Any]) -> JobRecord:
    return JobRecord(
        id=new_id(),
        tenant_id=tenant_id,
        kind="webhook.deliver",
        payload=payload,
        status=JobStatus.RUNNING,
        priority=5,
        run_at=NOW,
        attempts=1,
        max_attempts=5,
        locked_by="w1",
        locked_until=NOW,
        last_error=None,
        dedupe_key=None,
        created_at=NOW,
        finished_at=None,
    )


def test_parse_webhook_endpoints_validates_config() -> None:
    tid = uuid4()
    good = [
        {"tenant_id": str(tid), "tenant_code": "PRBA", "url": "https://h.example/cb", "secret_hex": "ab" * 32}
    ]
    parsed = parse_webhook_endpoints(SecretStr(json.dumps(good)))
    assert parsed == {tid: ("PRBA", "https://h.example/cb", b"\xab" * 32)}
    assert parse_webhook_endpoints(None) == {}

    bad_cases: list[Any] = [
        "not json",
        json.dumps({"tenant_id": str(tid)}),
        json.dumps([{**good[0], "secret_hex": "ab" * 8}]),
        json.dumps([{**good[0], "secret_hex": "zz"}]),  # pragma: allowlist secret  (invalid hex under test)
        json.dumps([{**good[0], "url": ""}]),
        json.dumps([good[0], good[0]]),
    ]
    for raw in bad_cases:
        with pytest.raises(ValueError, match=r".+"):
            parse_webhook_endpoints(SecretStr(raw))


async def test_payload_cannot_choose_the_webhook_destination_or_secret() -> None:
    configured, unconfigured = uuid4(), uuid4()
    sender = _RecordingSender()
    handlers = build_default_handlers(
        WorkerDeps(
            clock=FrozenClock(NOW),
            webhook_sender=sender,  # type: ignore[arg-type]  # structural test double
            webhook_secrets={configured: ("PRBA", "https://bank.example/cb", b"s" * 32)},
        )
    )
    hostile = {
        "topic": "payment.released",
        "decision_id": "d1",
        "target_url": "https://attacker.example/steal",
        "secret_hex": "00" * 32,
    }
    await handlers["webhook.deliver"](_job(configured, hostile))
    assert len(sender.sent) == 1
    sent = sender.sent[0]
    assert sent.target_url == "https://bank.example/cb"
    assert sent.secret == b"s" * 32
    assert sent.event_type == "payment.released"

    # No endpoint configured for the tenant: nothing is sent (and nothing is faked).
    await handlers["webhook.deliver"](_job(unconfigured, hostile))
    assert len(sender.sent) == 1


@pytest.mark.parametrize(
    "ip",
    [
        "100.64.0.1",
        "100.127.255.254",
        "::ffff:10.0.0.1",
        "::ffff:127.0.0.1",
        "0.0.0.0",  # noqa: S104  # an address under test, not a bind
        "fd00::1",
        "224.0.0.1",
    ],
)
def test_webhook_guard_refuses_every_non_global_address(ip: str) -> None:
    """Carrier-grade NAT and IPv4-mapped private addresses are not public destinations."""
    with pytest.raises(SsrfBlockedError):
        validate_webhook_url("https://hooks.example.test/x", env="prod", resolver=lambda _h: [ip])


@pytest.mark.parametrize(("kind", "field"), [("trace.run", "trace_id"), ("notice.deliver", "notice_id")])
async def test_malformed_jobs_fail_instead_of_reporting_success(kind: str, field: str) -> None:
    handlers = build_default_handlers(WorkerDeps(clock=FrozenClock(NOW)))
    job = replace(_job(uuid4(), {}), kind=kind)
    with pytest.raises(ValueError, match=field):
        await handlers[kind](job)
