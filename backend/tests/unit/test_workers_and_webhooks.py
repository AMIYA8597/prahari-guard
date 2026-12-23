"""Unit tests for Phase B7 worker runtime, outbox fan-out, backoff, SSRF guard, and webhooks."""

from __future__ import annotations

import asyncio
import hmac
import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import httpx
import pytest

from prahari.adapters.db.repositories.workers_repo import PostgresJobQueueRepository
from prahari.adapters.features.memory import InMemoryFeatureStore
from prahari.adapters.notify.webhook import (
    SsrfBlockedError,
    WebhookDispatch,
    WebhookSender,
    sign_webhook_payload,
    validate_webhook_url,
)
from prahari.core.clock import MutableClock
from prahari.core.ids import new_id
from prahari.domain.enums import JobStatus
from prahari.main import create_app
from prahari.ports.workers import EnqueueJobCmd, JobRecord
from prahari.workers.handlers.builtin import WorkerDeps, build_default_handlers
from prahari.workers.runner import WorkerRuntime, compute_backoff_seconds
from tests.conftest import make_test_settings
from tests.factories.workers_fakes import InMemoryJobQueueRepository


def test_ssrf_guard_blocks_private_loopback_linklocal_and_http_in_prod() -> None:
    """Assert webhook SSRF validator rejects internal/metadata targets and insecure schemes."""
    for bad_url in (
        "http://bank.example.com/hook",
        "https://localhost/hook",
        "https://127.0.0.1/hook",
        "https://169.254.169.254/latest/meta-data",
        "https://10.0.0.8/hook",
    ):
        with pytest.raises(SsrfBlockedError):
            validate_webhook_url(bad_url, env="prod")

    # Hostname resolving to private IP via DNS must be rejected
    with pytest.raises(SsrfBlockedError):
        validate_webhook_url(
            "https://internal.partner.test/hook",
            env="prod",
            resolver=lambda _host: ["192.168.10.20"],
        )

    # Public IP passes
    validate_webhook_url(
        "https://webhooks.partner-bank.example/prahari",
        env="prod",
        resolver=lambda _host: ["93.184.216.34"],
    )


async def test_webhook_sender_signs_payload_and_delivers() -> None:
    """Verify S10.5 `X-Prahari-Webhook-Signature` HMAC matches payload bytes and timestamp."""
    captured: list[httpx.Request] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(202, json={"ok": True})

    now = datetime(2026, 12, 4, 15, 0, tzinfo=UTC)
    secret = b"webhook-signing-key-32-bytes-ok!"
    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
        sender = WebhookSender(
            env="prod",
            http_client=client,
            resolver=lambda _host: ["93.184.216.34"],
        )
        status = await sender.send(
            WebhookDispatch(
                event_id=uuid4(),
                event_type="payment.released",
                created_at=now,
                tenant_code="PRBA",
                data={"decision_id": "d1"},
                target_url="https://hooks.prba.example/events",
                secret=secret,
            )
        )
    assert status == 202
    assert len(captured) == 1
    req = captured[0]
    ts_str = str(int(now.timestamp()))
    expected_sig = sign_webhook_payload(
        secret=secret, timestamp_unix=int(now.timestamp()), body_bytes=req.content
    )
    assert req.headers["X-Prahari-Webhook-Signature"] == expected_sig
    body = json.loads(req.content)
    assert body["tenant_code"] == "PRBA"
    # Direct HMAC check
    raw_v1 = hmac.new(secret, f"{ts_str}.".encode() + req.content, "sha256").hexdigest()
    assert req.headers["X-Prahari-Webhook-Signature"].endswith(raw_v1)


async def test_outbox_relay_retry_backoff_dead_letter_and_lease_reclaim() -> None:
    """Verify outbox deduplicated fan-out, exponential backoff, DEAD transition, and lease reclaim."""
    now = datetime(2026, 12, 4, 15, 0, tzinfo=UTC)
    clock = MutableClock(now)
    repo = InMemoryJobQueueRepository()
    tid = uuid4()

    # Deterministic backoff math check
    assert compute_backoff_seconds(1, jitter_factor=1.0) == pytest.approx(10.0)
    assert compute_backoff_seconds(20, jitter_factor=1.0) == pytest.approx(900.0)

    ev = repo.add_outbox_event(
        tenant_id=tid,
        topic="payment.released",
        payload={"decision_id": "d-100"},
        occurred_at=now,
    )

    seen_jobs: list[str] = []

    async def _ok_handler(job: JobRecord) -> None:
        seen_jobs.append(job.kind)

    async def _flaky_handler(job: JobRecord) -> None:
        _ = job
        raise RuntimeError("downstream webhook timeout")

    runtime = WorkerRuntime(
        repo=repo,
        clock=clock,
        handlers={
            **build_default_handlers(WorkerDeps(clock=clock)),
            "payment.released.notify": _ok_handler,
            "webhook.deliver": _flaky_handler,
        },
        # Explicit fan-out: this test is about retry bookkeeping across two subscribers,
        # not about which kinds the production map subscribes.
        subscribers={"payment.released": ("payment.released.notify", "webhook.deliver")},
    )

    # 1st tick: relays 1 outbox event -> 2 jobs, processes both (1 succeeded, 1 retried)
    s1 = await runtime.tick_once()
    assert s1.outbox_relayed == 1
    assert s1.jobs_claimed == 2
    assert s1.jobs_succeeded == 1
    assert s1.jobs_retried == 1
    assert seen_jobs == ["payment.released.notify"]

    # Dedupe guard prevents re-enqueuing same outbox dedupe key
    dup_added = await repo.enqueue_job(
        EnqueueJobCmd(
            id=new_id(),
            tenant_id=tid,
            kind="webhook.deliver",
            payload={},
            run_at=now,
            created_at=now,
            dedupe_key=f"{ev.id}:webhook.deliver",
        )
    )
    assert dup_added is False

    # Advance past backoff retries until max_attempts=5 transitions job to DEAD
    for _ in range(4):
        clock.advance(timedelta(minutes=20))
        await runtime.tick_once()

    dead_jobs = [j for j in repo.jobs.values() if j.status is JobStatus.DEAD]
    assert len(dead_jobs) == 1
    assert dead_jobs[0].attempts == 5

    # Expired RUNNING lease is reclaimed on next tick
    stuck_id = new_id()
    await repo.enqueue_job(
        EnqueueJobCmd(
            id=stuck_id,
            tenant_id=tid,
            kind="consortium.aggregate",
            payload={},
            run_at=now,
            created_at=now,
        )
    )
    claimed = await repo.claim_jobs(worker_id="dead-worker", limit=1, now=clock.now(), lease_seconds=60)
    assert len(claimed) == 1
    clock.advance(timedelta(seconds=61))
    s_reclaim = await runtime.tick_once()
    assert s_reclaim.reclaimed_leases == 1
    assert s_reclaim.jobs_succeeded == 1


async def test_builtin_handlers_run_forever_and_unknown_job_dead_letter() -> None:
    """Exercise mule_features_update, webhook_deliver, run_forever stop, and missing-handler DEAD."""
    now = datetime(2026, 12, 4, 15, 0, tzinfo=UTC)
    clock = MutableClock(now)
    mem_features = InMemoryFeatureStore()
    repo = InMemoryJobQueueRepository()
    tid = uuid4()
    acct_id = uuid4()

    sent_reqs: list[httpx.Request] = []

    def _ok_transport(req: httpx.Request) -> httpx.Response:
        sent_reqs.append(req)
        return httpx.Response(200)

    async with httpx.AsyncClient(transport=httpx.MockTransport(_ok_transport)) as http_client:
        sender = WebhookSender(
            env="prod",
            http_client=http_client,
            resolver=lambda _h: ["93.184.216.34"],
        )
        deps = WorkerDeps(
            clock=clock,
            feature_store=mem_features,
            webhook_sender=sender,
            webhook_secrets={tid: ("PRBA", "https://hooks.prba.example/cb", b"w" * 32)},
        )
        runtime = WorkerRuntime(repo=repo, clock=clock, handlers=build_default_handlers(deps))

        await repo.enqueue_job(
            EnqueueJobCmd(
                id=new_id(),
                tenant_id=tid,
                kind="mule.features.update",
                payload={"account_id": str(acct_id)},
                run_at=now,
                created_at=now,
            )
        )
        await repo.enqueue_job(
            EnqueueJobCmd(
                id=new_id(),
                tenant_id=tid,
                kind="webhook.deliver",
                payload={"topic": "payment.released", "decision_id": "d1"},
                run_at=now,
                created_at=now,
            )
        )
        await repo.enqueue_job(
            EnqueueJobCmd(
                id=new_id(),
                tenant_id=tid,
                kind="nonexistent.kind",
                payload={},
                run_at=now,
                created_at=now,
            )
        )

        stop = asyncio.Event()

        async def _stop_soon() -> None:
            await asyncio.sleep(0.05)
            stop.set()

        await asyncio.gather(
            runtime.run_forever(stop_event=stop, poll_interval_seconds=0.01),
            _stop_soon(),
        )

    assert len(sent_reqs) == 1
    assert [j.status for j in repo.jobs.values()].count(JobStatus.SUCCEEDED) == 2
    assert [j.status for j in repo.jobs.values()].count(JobStatus.DEAD) == 1


async def test_postgres_job_queue_repo_with_stub_engine() -> None:
    """Exercise PostgresJobQueueRepository SQL queries using deterministic connection stub."""
    now = datetime(2026, 12, 4, 15, 0, tzinfo=UTC)
    tid = uuid4()
    jid = new_id()
    ev_id = new_id()
    dec_id = new_id()

    class _FakeRes:
        def __init__(self, rows: list[Any], *, rowcount: int = 1, scalar: Any = 0) -> None:
            self._rows = rows
            self.rowcount = rowcount
            self._scalar = scalar

        def all(self) -> list[Any]:
            return self._rows

        def first(self) -> Any:
            return self._rows[0] if self._rows else None

        def scalar_one(self) -> Any:
            return self._scalar

        def scalars(self) -> _FakeRes:
            return self

    job_row = SimpleNamespace(
        id=jid,
        tenant_id=tid,
        kind="consortium.aggregate",
        payload={"decision_id": str(dec_id)},
        status="RUNNING",
        priority=5,
        run_at=now,
        attempts=1,
        max_attempts=5,
        locked_by="w1",
        locked_until=now + timedelta(seconds=60),
        last_error=None,
        dedupe_key=None,
        created_at=now,
        finished_at=None,
    )
    dec_row = SimpleNamespace(
        id=dec_id,
        tenant_id=tid,
        state="DELAYED",
        release_at=now - timedelta(minutes=5),
        confirm_expires_at=None,
        next_deadline_at=now - timedelta(minutes=5),
        obligations=["DELAY"],
        version=1,
    )

    queues: list[list[_FakeRes]] = [
        [_FakeRes([]), _FakeRes([]), _FakeRes([SimpleNamespace(id=jid)])],  # enqueue_job
        [_FakeRes([]), _FakeRes([]), _FakeRes([job_row])],  # claim_jobs
        [_FakeRes([]), _FakeRes([]), _FakeRes([], rowcount=1)],  # reclaim_expired_leases
        [_FakeRes([]), _FakeRes([]), _FakeRes([])],  # mark_job_succeeded
        [_FakeRes([]), _FakeRes([]), _FakeRes([])],  # mark_job_failed
        [
            _FakeRes([]),
            _FakeRes([]),
            _FakeRes(
                [
                    SimpleNamespace(
                        id=ev_id, tenant_id=tid, topic="payment.decided", payload={}, occurred_at=now
                    )
                ]
            ),
            _FakeRes([]),
            _FakeRes([]),
        ],  # relay_outbox
        [_FakeRes([]), _FakeRes([]), _FakeRes([tid])],  # sweep_due_payments (list tenants)
        [
            _FakeRes([]),
            _FakeRes([]),
            _FakeRes([dec_row]),  # select due rows
            _FakeRes([], rowcount=1),  # update decision
            _FakeRes([]),  # insert payment_events
            _FakeRes([]),  # insert outbox
            _FakeRes([]),  # pg_advisory_xact_lock
            _FakeRes([]),  # select prev audit
            _FakeRes([]),  # insert audit_log
        ],
        [_FakeRes([]), _FakeRes([]), _FakeRes([], scalar=3)],  # queue_depth
    ]

    class _StubConn:
        def __init__(self, q: list[_FakeRes]) -> None:
            self._q = q

        async def execute(self, _stmt: Any, _params: Any = None) -> _FakeRes:
            return self._q.pop(0)

        def begin_nested(self) -> _StubSavepoint:
            # The payment sweeper wraps each row in a savepoint; the stub has no rollback to model.
            return _StubSavepoint()

    class _StubSavepoint:
        async def __aenter__(self) -> None:
            return None

        async def __aexit__(self, *_a: Any) -> None:
            return None

    class _StubCtx:
        def __init__(self, conn: _StubConn) -> None:
            self._conn = conn

        async def __aenter__(self) -> _StubConn:
            return self._conn

        async def __aexit__(self, *_a: Any) -> None:
            return None

    class _StubEngine:
        def begin(self) -> _StubCtx:
            return _StubCtx(_StubConn(queues.pop(0)))

    stub: Any = _StubEngine()
    pg_repo = PostgresJobQueueRepository(stub)
    assert await pg_repo.enqueue_job(
        EnqueueJobCmd(
            id=jid, tenant_id=tid, kind="consortium.aggregate", payload={}, run_at=now, created_at=now
        )
    )
    assert len(await pg_repo.claim_jobs(worker_id="w1", limit=5, now=now)) == 1
    assert await pg_repo.reclaim_expired_leases(now=now) == 1
    assert await pg_repo.mark_job_succeeded(job_id=jid, worker_id="w1", now=now) is True
    assert (
        await pg_repo.mark_job_failed(job_id=jid, worker_id="w1", next_run_at=now, error="err", now=now)
        is JobStatus.QUEUED
    )
    assert (
        await pg_repo.relay_outbox(
            batch_size=10, subscribers={"payment.decided": ("payment.decided.audit",)}, now=now
        )
        == 1
    )
    assert await pg_repo.sweep_due_payments(now=now) == 1
    assert await pg_repo.queue_depth() == 3


async def test_inprocess_worker_lifespan_starts_processes_and_shuts_down() -> None:
    """Verify RUN_INPROCESS_WORKER=True starts background loop on lifespan startup and cancels cleanly."""
    now = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
    clock = MutableClock(now)
    job_repo = InMemoryJobQueueRepository()
    jid = new_id()
    await job_repo.enqueue_job(
        EnqueueJobCmd(
            id=jid,
            tenant_id=uuid4(),
            kind="consortium.aggregate",
            payload={"ok": True},
            run_at=now,
            created_at=now,
        )
    )
    runtime = WorkerRuntime(
        repo=job_repo,
        clock=clock,
        handlers=build_default_handlers(WorkerDeps(clock=clock)),
        worker_id="inprocess-test",
    )
    cfg = make_test_settings(RUN_INPROCESS_WORKER=True, WORKER_POLL_INTERVAL_MS=100)
    app = create_app(cfg)
    app.state.clock = clock
    app.state.worker_runtime = runtime

    async with app.router.lifespan_context(app):
        worker_task = getattr(app.state, "inprocess_worker_task", None)
        assert worker_task is not None
        assert not worker_task.done()
        for _ in range(25):
            if job_repo.jobs[jid].status is JobStatus.SUCCEEDED:
                break
            await asyncio.sleep(0.02)
        assert job_repo.jobs[jid].status is JobStatus.SUCCEEDED

    assert worker_task.done()
