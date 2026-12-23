"""API, worker, cross-bank isolation, and stub-Postgres tests for Phase B10 trace."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import httpx
import jwt as pyjwt
from pydantic import SecretStr

from prahari.adapters.auth.rate_limit import InMemoryGcraRateLimiter
from prahari.adapters.db.repositories.trace_repo import PostgresTraceRepository
from prahari.api.security import JwksVerifier
from prahari.core.clock import MutableClock
from prahari.core.crypto import AesGcmKeyring
from prahari.domain.enums import (
    ActorType,
    PaymentRail,
    Role,
    TenantKind,
    TraceStrategy,
    TxnDirection,
)
from prahari.main import create_app
from prahari.ports.trace import CreateComplaintCmd, TraceActor
from prahari.workers.handlers.builtin import WorkerDeps, build_default_handlers
from prahari.workers.runner import WorkerRuntime
from tests.conftest import make_test_settings
from tests.factories.auth_fakes import FakeAuthRepository, FakeIdempotencyStore, FakeNonceStore
from tests.factories.trace_fakes import InMemoryTraceRepository
from tests.factories.workers_fakes import InMemoryJobQueueRepository

_HS_SECRET = "b10-test-hs256-secret-32-bytes-minimum!"  # noqa: S105  # pragma: allowlist secret


def _tok(uid: UUID, settings: Any, clock: MutableClock) -> str:
    return str(
        pyjwt.encode(
            {
                "sub": str(uid),
                "aud": settings.SUPABASE_JWT_AUDIENCE,
                "iss": settings.effective_jwt_issuer,
                "iat": int(clock.now().timestamp()) - 10,
                "nbf": int(clock.now().timestamp()) - 10,
                "exp": int(clock.now().timestamp()) + 36000,
            },
            _HS_SECRET,
            algorithm="HS256",
        )
    )


def _build_cross_bank_trace_app() -> tuple[Any, ...]:
    now = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
    clock = MutableClock(now)
    settings = make_test_settings(
        SUPABASE_JWT_SECRET=SecretStr(_HS_SECRET),
        RATE_LIMIT_DEFAULT_PER_SEC=500,
    )
    auth_repo = FakeAuthRepository()
    tenant_a, tenant_b, tenant_c = uuid4(), uuid4(), uuid4()
    auth_repo.register_tenant(tenant_a, "PRBA", TenantKind.BANK)
    auth_repo.register_tenant(tenant_b, "PRBB", TenantKind.BANK)
    auth_repo.register_tenant(tenant_c, "PRBC", TenantKind.BANK)

    user_a, user_b, user_c = uuid4(), uuid4(), uuid4()
    auth_repo.memberships[(tenant_a, user_a, Role.ANALYST)] = ("Analyst A", True)
    auth_repo.memberships[(tenant_b, user_b, Role.ANALYST)] = ("Analyst B", True)
    auth_repo.memberships[(tenant_c, user_c, Role.ANALYST)] = ("Analyst C", True)

    trace_repo = InMemoryTraceRepository()
    job_repo = InMemoryJobQueueRepository()
    app = create_app(settings)
    app.state.clock = clock
    app.state.auth_repo = auth_repo
    app.state.nonce_store = FakeNonceStore()
    app.state.idempotency_store = FakeIdempotencyStore()
    app.state.rate_limiter = InMemoryGcraRateLimiter()
    app.state.jwks_verifier = JwksVerifier(settings=settings, clock=clock)
    app.state.trace_repo = trace_repo

    trace_repo.seed_customer(tenant_a, "CIF-VICTIM-1")
    acct_a, acct_b, acct_c = uuid4(), uuid4(), uuid4()
    trace_repo.seed_account(tenant_id=tenant_a, account_id=acct_a, bank_code="PRBA", balance_paise=0)
    trace_repo.seed_account(tenant_id=tenant_b, account_id=acct_b, bank_code="PRBB", balance_paise=250_000)
    trace_repo.seed_account(tenant_id=tenant_c, account_id=acct_c, bank_code="PRBC", balance_paise=750_000)
    trace_repo.seed_txn(
        tenant_id=tenant_b,
        account_id=acct_b,
        direction=TxnDirection.CREDIT,
        amount_paise=1_000_000,
        occurred_at=now - timedelta(minutes=30),
        rrn="RRN-101",
        counterparty_bank_code="PRBA",
    )
    trace_repo.seed_txn(
        tenant_id=tenant_b,
        account_id=acct_b,
        direction=TxnDirection.DEBIT,
        amount_paise=750_000,
        occurred_at=now - timedelta(minutes=20),
        rrn="RRN-202",
        balance_after_paise=250_000,
        counterparty_bank_code="PRBC",
    )
    trace_repo.seed_txn(
        tenant_id=tenant_c,
        account_id=acct_c,
        direction=TxnDirection.CREDIT,
        amount_paise=750_000,
        occurred_at=now - timedelta(minutes=20),
        rrn="RRN-202",
        counterparty_bank_code="PRBB",
    )
    hdrs = tuple({"Authorization": f"Bearer {_tok(u, settings, clock)}"} for u in (user_a, user_b, user_c))
    return app, now, clock, trace_repo, job_repo, (acct_a, acct_b, acct_c), hdrs, tenant_a


async def _assert_recommendation_actions(
    client: httpx.AsyncClient,
    *,
    trace_id: str,
    accts: tuple[UUID, UUID],
    hdrs: tuple[dict[str, str], dict[str, str], dict[str, str]],
    trace_repo: InMemoryTraceRepository,
) -> None:
    acct_b, acct_c = accts
    hdr_a, hdr_b, hdr_c = hdrs
    # T-TRC-08: Bank B sees only Bank B rec; Bank C sees only Bank C rec; Bank A sees 0 recs
    recs_a = (await client.get(f"/v1/traces/{trace_id}/recommendations", headers=hdr_a)).json()["items"]
    recs_b = (await client.get(f"/v1/traces/{trace_id}/recommendations", headers=hdr_b)).json()["items"]
    recs_c = (await client.get(f"/v1/traces/{trace_id}/recommendations", headers=hdr_c)).json()["items"]
    assert len(recs_a) == 0
    assert len(recs_b) == 1
    assert recs_b[0]["account_id"] == str(acct_b)
    assert len(recs_c) == 1
    assert recs_c[0]["account_id"] == str(acct_c)

    # Bank A cannot accept Bank B's recommendation -> 404
    rec_b_id = recs_b[0]["id"]
    assert (
        await client.post(
            f"/v1/trace-recommendations/{rec_b_id}:accept",
            headers={**hdr_a, "Idempotency-Key": "rec-cross-01"},
        )
    ).status_code == 404

    # Bank B accepts its own recommendation -> creates PROPOSED hold; second accept -> 409
    r_acc = await client.post(
        f"/v1/trace-recommendations/{rec_b_id}:accept",
        headers={**hdr_b, "Idempotency-Key": "rec-accept-01"},
    )
    assert r_acc.status_code == 200
    assert r_acc.json()["status"] == "ACCEPTED"
    assert UUID(r_acc.json()["hold_id"]) in trace_repo.created_holds

    assert (
        await client.post(
            f"/v1/trace-recommendations/{rec_b_id}:accept",
            headers={**hdr_b, "Idempotency-Key": "rec-accept-02"},
        )
    ).status_code == 409

    # Bank C rejects its own recommendation
    rec_c_id = recs_c[0]["id"]
    r_rej = await client.post(
        f"/v1/trace-recommendations/{rec_c_id}:reject",
        headers={**hdr_c, "Idempotency-Key": "rec-reject-01"},
        json={"reason": "Account verified as regular vendor"},
    )
    assert r_rej.status_code == 200
    assert r_rej.json()["status"] == "REJECTED"


async def test_complaint_to_cross_bank_trace_and_tenant_scoped_recommendations() -> None:
    """T-TRC-08 & F6: Bank A complaint traces A -> B -> C; each bank sees only its own recommendations."""
    app, now, clock, trace_repo, job_repo, accts, hdrs, tenant_a = _build_cross_bank_trace_app()
    _acct_a, acct_b, acct_c = accts
    hdr_a, hdr_b, _hdr_c = hdrs

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        r_comp = await client.post(
            "/v1/complaints",
            headers={**hdr_a, "Idempotency-Key": "comp-create-01"},
            json={
                "complaint_ref": "COMP-2026-0001",
                "customer_ref": "CIF-VICTIM-1",
                "reported_at": now.isoformat(),
                "txn_rrns": ["RRN-101"],
                "total_amount_paise": 1_000_000,
                "narrative": "Coerced under fake digital arrest call",
                "strategy": "LIFO",
            },
        )
        assert r_comp.status_code == 202
        trace_id = r_comp.json()["trace_id"]

        assert (
            await client.post(
                "/v1/complaints",
                headers={**hdr_a, "Idempotency-Key": "comp-create-02"},
                json={
                    "complaint_ref": "COMP-2026-0001",
                    "customer_ref": "CIF-VICTIM-1",
                    "reported_at": now.isoformat(),
                    "txn_rrns": ["RRN-101"],
                    "total_amount_paise": 1_000_000,
                },
            )
        ).status_code == 409

        runtime = WorkerRuntime(
            repo=job_repo,
            clock=clock,
            handlers=build_default_handlers(WorkerDeps(clock=clock, trace_repo=trace_repo)),
        )
        job_repo.add_outbox_event(
            tenant_id=tenant_a,
            topic="complaint.received",
            payload={"trace_id": trace_id},
            occurred_at=now,
        )
        tick = await runtime.tick_once()
        assert tick.jobs_succeeded == 1

        r_tr = await client.get(f"/v1/traces/{trace_id}", headers=hdr_a)
        assert r_tr.status_code == 200
        assert r_tr.json()["status"] == "DONE"
        assert r_tr.json()["total_recoverable_paise"] == 1_000_000
        assert (await client.get(f"/v1/traces/{trace_id}", headers=hdr_b)).status_code == 404

        await _assert_recommendation_actions(
            client,
            trace_id=trace_id,
            accts=(acct_b, acct_c),
            hdrs=hdrs,
            trace_repo=trace_repo,
        )

        # Graph neighbourhood API
        r_graph = await client.get(f"/v1/graph/accounts/{acct_b}/neighbourhood?hops=2", headers=hdr_b)
        assert r_graph.status_code == 200
        assert len(r_graph.json()["edges"]) == 2
        assert (
            await client.get(f"/v1/graph/accounts/{acct_b}/neighbourhood", headers=hdr_a)
        ).status_code == 404


async def test_postgres_trace_repo_with_stub_engine() -> None:
    """Exercise PostgresTraceRepository SQL paths deterministically with stub engine."""
    now = datetime(2026, 12, 4, 14, 0, tzinfo=UTC)
    tid, cust_id, cid, trace_id, acct_id = uuid4(), uuid4(), uuid4(), uuid4(), uuid4()
    rec_id = uuid4()
    settings = make_test_settings()
    keyring = AesGcmKeyring(settings.pii_keys, settings.PII_ACTIVE_KID)

    class _Res:
        def __init__(self, rows: list[Any]) -> None:
            self._rows = rows

        def all(self) -> list[Any]:
            return self._rows

        def first(self) -> Any:
            return self._rows[0] if self._rows else None

        def one(self) -> Any:
            return self._rows[0]

    def _eng(script: list[_Res]) -> Any:
        it = iter(script)

        class _C:
            async def execute(self, *_a: Any, **_kw: Any) -> _Res:
                return next(it)

        class _Tx:
            async def __aenter__(self) -> _C:
                return _C()

            async def __aexit__(self, *_a: Any) -> None:
                return None

        return SimpleNamespace(begin=_Tx)

    comp_row = SimpleNamespace(
        id=cid,
        tenant_id=tid,
        complaint_ref="C-1",
        customer_id=cust_id,
        reported_at=now,
        total_amount_paise=500_000,
        txn_rrns=["RRN-1"],
        status="RECEIVED",
        created_at=now,
    )
    trace_row = SimpleNamespace(
        id=trace_id,
        complaint_id=cid,
        requested_by_tenant_id=tid,
        strategy="HAIRCUT",
        params={"txn_rrns": ["RRN-1"]},
        status="QUEUED",
        started_at=None,
        finished_at=None,
        truncated=False,
        total_seed_paise=None,
        total_recoverable_paise=None,
        total_exited_paise=None,
        total_untraceable_paise=None,
        summary=None,
    )
    done_trace = SimpleNamespace(
        **{
            **trace_row.__dict__,
            "status": "DONE",
            "total_seed_paise": 500_000,
            "total_recoverable_paise": 500_000,
            "total_exited_paise": 0,
            "total_untraceable_paise": 0,
            "summary": {"nodes_visited": 1},
        }
    )
    audit_prev = SimpleNamespace(seq=0, hash=b"\x00" * 32)
    repo = PostgresTraceRepository(
        _eng(
            [
                _Res([]),
                _Res([]),  # tenant_tx
                _Res([SimpleNamespace(id=cust_id)]),  # customer
                _Res([comp_row]),  # insert complaint
                _Res([trace_row]),  # insert trace
                _Res([]),  # insert outbox
                _Res([]),  # adv lock
                _Res([audit_prev]),  # prev audit
                _Res([]),  # insert audit
            ]
        ),
        keyring=keyring,
    )
    comp, tr = await repo.create_complaint(
        CreateComplaintCmd(
            actor=TraceActor(tid, ActorType.USER, "u1", uuid4()),
            complaint_ref="C-1",
            customer_ref="CIF-1",
            reported_at=now,
            total_amount_paise=500_000,
            txn_rrns=("RRN-1",),
            narrative="test",
            strategy=TraceStrategy.HAIRCUT,
            now=now,
        )
    )
    assert comp.id == cid
    assert tr.id == trace_id

    # execute_trace stub
    seed_txn = SimpleNamespace(
        id=uuid4(),
        tenant_id=tid,
        account_id=acct_id,
        direction=TxnDirection.CREDIT.value,
        rail=PaymentRail.UPI.value,
        amount_paise=500_000,
        balance_after_paise=500_000,
        occurred_at=now - timedelta(minutes=5),
        rrn="RRN-1",
    )
    repo._engine = _eng(
        [
            _Res([]),
            _Res([]),  # network_tx
            _Res([trace_row]),  # select trace
            _Res([]),  # set_config app.tenant_id
            _Res([comp_row]),  # select complaint
            _Res([]),  # update trace RUNNING
            _Res([seed_txn]),  # seed credits
            _Res([seed_txn]),  # debit prefetch
            _Res([SimpleNamespace(tenant_id=tid, account_id=acct_id, rrn="RRN-1")]),  # credit prefetch
            _Res([SimpleNamespace(id=acct_id, tenant_id=tid, balance_paise=500_000)]),  # balances
            _Res([]),  # insert trace_recommendations
            _Res([done_trace]),  # update traces DONE
            _Res([]),  # update complaints TRACED
            _Res([]),  # insert outbox
        ]
    )
    done = await repo.execute_trace(trace_id=trace_id, now=now)
    assert done.total_recoverable_paise == 500_000

    # get_trace + list_recommendations + accept_recommendation + neighbourhood
    repo._engine = _eng([_Res([]), _Res([]), _Res([done_trace])])
    assert await repo.get_trace(tenant_id=tid, trace_id=trace_id) is not None

    rec_row = SimpleNamespace(
        id=rec_id,
        trace_id=trace_id,
        tenant_id=tid,
        account_id=acct_id,
        hop=1,
        tainted_paise=500_000,
        recoverable_paise=500_000,
        first_arrival_at=now,
        rank=1,
        status="PENDING",
        hold_id=None,
        created_at=now,
    )
    repo._engine = _eng([_Res([]), _Res([]), _Res([rec_row])])
    assert len(await repo.list_recommendations(tenant_id=tid, trace_id=trace_id)) == 1

    repo._engine = _eng(
        [
            _Res([]),
            _Res([]),
            _Res([rec_row]),
            _Res([SimpleNamespace(balance_paise=500_000, account_type="INDIVIDUAL", status="ACTIVE")]),
            _Res([]),  # insert hold
            _Res([]),  # insert hold_event
            _Res([SimpleNamespace(**{**rec_row.__dict__, "status": "ACCEPTED", "hold_id": uuid4()})]),
            _Res([]),
            _Res([audit_prev]),
            _Res([]),
        ]
    )
    acc_rec, _hid = await repo.accept_recommendation(
        actor=TraceActor(tid, ActorType.USER, "u1", uuid4()),
        rec_id=rec_id,
        now=now,
    )
    assert acc_rec.status.value == "ACCEPTED"

    txn_edge = SimpleNamespace(
        id=uuid4(),
        direction="DEBIT",
        amount_paise=200_000,
        rail=PaymentRail.UPI.value,
        rrn="RRN-9",
        occurred_at=now,
        counterparty_bank_code="PRBB",
        counterparty_bidx=b"\x01" * 32,
        counterparty_net_id=None,
    )
    repo._engine = _eng(
        [
            _Res([]),
            _Res([]),
            _Res([SimpleNamespace(id=acct_id, ifsc="PRBA0000001")]),
            _Res([txn_edge]),
            _Res([]),
        ]
    )
    nb = await repo.get_account_neighbourhood(tenant_id=tid, account_id=acct_id, hops=2, since=None)
    assert nb is not None
    assert len(nb.edges) == 1
