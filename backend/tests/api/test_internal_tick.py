"""API tests for /internal/jobs/tick HMAC verification and overdue payment sweeping."""

from __future__ import annotations

import hmac
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx

from prahari.core.clock import MutableClock
from prahari.core.ids import new_id
from prahari.domain.enums import ActorType, DecisionAction, PaymentRail, PaymentState
from prahari.main import create_app
from prahari.ports.payments import PaymentDecisionRecord
from prahari.settings import Settings
from prahari.workers.handlers.builtin import WorkerDeps, build_default_handlers
from prahari.workers.runner import WorkerRuntime
from tests.conftest import make_test_settings
from tests.factories.auth_fakes import FakeNonceStore
from tests.factories.payments_fakes import InMemoryPaymentsRepository
from tests.factories.workers_fakes import InMemoryJobQueueRepository


def _tick_headers(settings: Settings, ts_unix: int, *, use_raw: bool = True) -> dict[str, str]:
    msg = str(ts_unix).encode("utf-8")
    key = settings.TICK_SECRET.get_secret_value().encode("utf-8") if use_raw else settings.tick_secret_bytes
    sig = hmac.new(key, msg, "sha256").hexdigest()
    return {"X-Tick-Timestamp": str(ts_unix), "X-Tick-Signature": sig}


async def test_internal_tick_hmac_auth_and_sweeper_effective_at() -> None:
    """Assert /internal/jobs/tick rejects bad/skewed signatures (401) and sweeps due delays."""
    now = datetime(2026, 12, 4, 15, 0, tzinfo=UTC)
    clock = MutableClock(now)
    settings = make_test_settings()
    app = create_app(settings)

    pay_repo = InMemoryPaymentsRepository()
    job_repo = InMemoryJobQueueRepository(payments_repo=pay_repo)
    runtime = WorkerRuntime(
        repo=job_repo,
        clock=clock,
        handlers=build_default_handlers(WorkerDeps(clock=clock)),
    )
    app.state.clock = clock
    app.state.nonce_store = FakeNonceStore()
    app.state.payments_repo = pay_repo
    app.state.job_queue_repo = job_repo
    app.state.worker_runtime = runtime

    tenant_id = uuid4()
    release_at = now + timedelta(minutes=60)
    dec_id = new_id()
    pay_repo.decisions[(tenant_id, dec_id)] = PaymentDecisionRecord(
        id=dec_id,
        tenant_id=tenant_id,
        created_at=now,
        txn_ref="SWEEP-1",
        payer_account_id=uuid4(),
        payer_customer_id=uuid4(),
        payee_bidx=b"\x01" * 32,
        payee_net_id=None,
        amount_paise=1_500_000,
        rail=PaymentRail.UPI,
        action=DecisionAction.DELAY,
        obligations=("DELAY",),
        delay_seconds=3600,
        reason_codes=("RBI_APP_LAG",),
        payer_score=0.2,
        payee_score=0.0,
        payer_model="baseline_payer@1.0.0",
        payee_model="fusion_v1",
        policy_version="2026.12.0",
        policy_hash="h",
        feature_schema_version="fs-1",
        feature_snapshot={},
        degraded=False,
        server_latency_ms=1.0,
        state=PaymentState.DELAYED,
        state_changed_at=now,
        release_at=release_at,
        confirm_expires_at=None,
        next_deadline_at=release_at,
        version=1,
    )
    pay_repo.events[(tenant_id, dec_id)] = []

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        # Anonymous & skewed timestamp -> 401
        assert (await client.post("/internal/jobs/tick")).status_code == 401
        assert (
            await client.post(
                "/internal/jobs/tick",
                headers=_tick_headers(settings, int(now.timestamp()) - 400),
            )
        ).status_code == 401
        assert (
            await client.post(
                "/internal/jobs/tick",
                headers={"X-Tick-Timestamp": str(int(now.timestamp())), "X-Tick-Signature": "0" * 64},
            )
        ).status_code == 401

        # Advance 75m (15m late sweeper) and trigger signed tick
        clock.advance(timedelta(minutes=75))
        tick_hdrs = _tick_headers(settings, int(clock.now().timestamp()), use_raw=False)
        r_ok = await client.post("/internal/jobs/tick", headers=tick_hdrs)
        assert r_ok.status_code == 200
        assert r_ok.json()["payments_swept"] == 1

        # Replaying the exact same signed tick within skew window must be rejected (401)
        r_replay = await client.post("/internal/jobs/tick", headers=tick_hdrs)
        assert r_replay.status_code == 401

    updated = pay_repo.decisions[(tenant_id, dec_id)]
    assert updated.state is PaymentState.APPROVED
    # T-SOP / S8.1: effective_at matches release deadline, not sweeper clock time
    assert updated.state_changed_at == release_at
    events = pay_repo.events[(tenant_id, dec_id)]
    assert events[-1].actor_type is ActorType.SYSTEM
    assert events[-1].effective_at == release_at
