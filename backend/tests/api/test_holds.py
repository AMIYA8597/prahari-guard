"""API, worker, notice, MIS, and stub-Postgres tests for Phase B9 SOP holds."""

from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import httpx
import jwt as pyjwt
from pydantic import SecretStr

from prahari.adapters.auth.rate_limit import InMemoryGcraRateLimiter
from prahari.adapters.db.repositories.holds_repo import PostgresHoldsRepository
from prahari.adapters.notify.notices import NoticeRenderer
from prahari.api.security import JwksVerifier
from prahari.application.admin_auth import IssueApiClientInput, issue_api_client
from prahari.client import SignedClient
from prahari.core.clock import MutableClock
from prahari.core.crypto import AesGcmKeyring
from prahari.domain.enums import (
    AccountStatus,
    AccountType,
    ActorType,
    ExplanationChannel,
    HoldBasis,
    HoldDecision,
    HoldScope,
    HoldState,
    LeaInstructionType,
    NoticeChannel,
    NoticeDeliveryStatus,
    Role,
    TenantKind,
)
from prahari.main import create_app
from prahari.ports.holds import (
    ApplyLeaInstructionCmd,
    ApproveHoldCmd,
    DecideHoldCmd,
    HoldActor,
    ProposeHoldCmd,
    RecordExplanationCmd,
    RejectHoldCmd,
)
from prahari.workers.handlers.builtin import WorkerDeps, build_default_handlers
from prahari.workers.runner import WorkerRuntime
from tests.conftest import make_test_settings
from tests.factories.auth_fakes import FakeAuthRepository, FakeIdempotencyStore, FakeNonceStore
from tests.factories.holds_fakes import FakeAccountMeta, InMemoryHoldsRepository
from tests.factories.workers_fakes import InMemoryJobQueueRepository

_HS_SECRET = "b9-test-hs256-secret-32-bytes-minimum!!"  # noqa: S105  # pragma: allowlist secret


def _make_tok(uid: UUID, settings: Any, clock: MutableClock) -> str:
    return str(
        pyjwt.encode(
            {
                "sub": str(uid),
                "aud": settings.SUPABASE_JWT_AUDIENCE,
                "iss": settings.effective_jwt_issuer,
                "iat": int(clock.now().timestamp()) - 10,
                "nbf": int(clock.now().timestamp()) - 10,
                "exp": int(clock.now().timestamp()) + (100 * 86400),
            },
            _HS_SECRET,
            algorithm="HS256",
        )
    )


async def _setup_b9() -> tuple[Any, ...]:
    now = datetime(2026, 12, 1, 6, 0, tzinfo=UTC)
    clock = MutableClock(now)
    settings = make_test_settings(
        SUPABASE_JWT_SECRET=SecretStr(_HS_SECRET),
        RATE_LIMIT_DEFAULT_PER_SEC=500,
    )
    auth_repo = FakeAuthRepository()
    tenant_a, tenant_b = uuid4(), uuid4()
    auth_repo.register_tenant(tenant_a, "PRBA", TenantKind.BANK)
    auth_repo.register_tenant(tenant_b, "PRBB", TenantKind.BANK)

    analyst_id, nodal_id, comp_id, other_id = uuid4(), uuid4(), uuid4(), uuid4()
    auth_repo.memberships[(tenant_a, analyst_id, Role.ANALYST)] = ("Analyst A", True)
    auth_repo.memberships[(tenant_a, nodal_id, Role.NODAL_OFFICER)] = ("Nodal A", True)
    auth_repo.memberships[(tenant_a, comp_id, Role.COMPLIANCE_OFFICER)] = ("Compliance A", True)
    auth_repo.memberships[(tenant_b, other_id, Role.NODAL_OFFICER)] = ("Nodal B", True)

    holds_repo = InMemoryHoldsRepository(cursor_signing_key=settings.cursor_signing_key_bytes)
    job_repo = InMemoryJobQueueRepository()
    acct_id = uuid4()
    cust_id = uuid4()
    holds_repo.register_account(
        FakeAccountMeta(
            tenant_id=tenant_a,
            account_id=acct_id,
            customer_id=cust_id,
            customer_ref="CIF-9001",
            account_number="998877664321",
            account_type=AccountType.INDIVIDUAL,
            status=AccountStatus.ACTIVE,
            balance_paise=420_000,
            has_digital_contact=True,
            preferred_language="en",
        )
    )
    app = create_app(settings)
    app.state.clock = clock
    app.state.auth_repo = auth_repo
    app.state.nonce_store = FakeNonceStore()
    app.state.idempotency_store = FakeIdempotencyStore()
    app.state.rate_limiter = InMemoryGcraRateLimiter()
    app.state.jwks_verifier = JwksVerifier(settings=settings, clock=clock)
    app.state.holds_repo = holds_repo
    issued_psp = await issue_api_client(
        repo=auth_repo,
        settings=settings,
        clock=clock,
        params=IssueApiClientInput(
            tenant_id=tenant_a,
            name="psp-inbox",
            scopes=["payments:customer"],
            allowed_ips=None,
            created_by=nodal_id,
        ),
    )
    return (
        clock,
        settings,
        tenant_a,
        analyst_id,
        nodal_id,
        comp_id,
        other_id,
        acct_id,
        holds_repo,
        job_repo,
        app,
        issued_psp,
    )


async def test_amount_hold_full_sop_lifecycle_late_sweeper_and_mis() -> None:
    """T-SOP-01..16: propose capped at balance -> approve -> notice -> CONTINUE -> auto-release."""
    (
        clock,
        settings,
        tenant_a,
        analyst_id,
        nodal_id,
        _comp_id,
        other_id,
        acct_id,
        holds_repo,
        job_repo,
        app,
        issued_psp,
    ) = await _setup_b9()

    hdr_an = {"Authorization": f"Bearer {_make_tok(analyst_id, settings, clock)}"}
    hdr_no = {"Authorization": f"Bearer {_make_tok(nodal_id, settings, clock)}"}
    hdr_ob = {"Authorization": f"Bearer {_make_tok(other_id, settings, clock)}"}

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        # Propose ₹6,000 when balance is ₹4,200 -> capped at ₹4,200 (I-08)
        r_prop = await client.post(
            "/v1/holds",
            headers={**hdr_an, "Idempotency-Key": "hold-prop-0001"},
            json={
                "account_id": str(acct_id),
                "scope": "AMOUNT",
                "amount_paise": 600_000,
                "basis": "SUSPECTED_MULE_TRANSACTION",
                "reason_codes": ["PAYEE_PASS_THROUGH_FAST"],
            },
        )
        assert r_prop.status_code == 201
        hold_id = r_prop.json()["hold_id"]
        assert r_prop.json()["effective_amount_paise"] == 420_000
        assert (await client.get(f"/v1/holds/{hold_id}", headers=hdr_ob)).status_code == 404

        r_app = await client.post(
            f"/v1/holds/{hold_id}:approve",
            headers={**hdr_no, "Idempotency-Key": "hold-app-00001"},
            json={"version": 1},
        )
        assert r_app.status_code == 200
        assert r_app.json()["state"] == "ACTIVE_AWAITING_EXPLANATION"
        assert "4321" in r_app.json()["notices"][0]["body"]

        # Notice delivery job stamps notified_at & simulated status via WorkerRuntime
        notice_id = r_app.json()["notices"][0]["id"]
        runtime = WorkerRuntime(
            repo=job_repo,
            clock=clock,
            handlers=build_default_handlers(WorkerDeps(clock=clock, holds_repo=holds_repo)),
        )
        runtime.register_sweeper(lambda now: holds_repo.sweep_due_holds(now=now))
        job_repo.add_outbox_event(
            tenant_id=tenant_a,
            topic="hold.notice_due",
            payload={"notice_id": notice_id, "hold_id": hold_id},
            occurred_at=clock.now(),
        )
        assert (await runtime.tick_once()).jobs_succeeded >= 1

        # Customer notices inbox enforces payments:customer scope (403 for Nodal Officer, 200 for PSP)
        assert (await client.get("/v1/customers/CIF-9001/notices", headers=hdr_no)).status_code == 403
        async with SignedClient(
            api_key=issued_psp.api_key,
            signing_secret=base64.b64decode(issued_psp.signing_secret_b64),
            base_url="http://test",
            transport=httpx.ASGITransport(app=app),
            clock=clock,
        ) as psp:
            r_inb = await psp.get("/v1/customers/CIF-9001/notices")
            assert r_inb.status_code == 200
            assert len(r_inb.json()["notices"]) == 1

        # Explanation day 5 -> UNDER_REVIEW
        clock.advance(timedelta(days=5))
        r_exp = await client.post(
            f"/v1/holds/{hold_id}/explanations",
            headers={**hdr_no, "Idempotency-Key": "hold-exp-00001"},
            json={"channel": "IN_APP", "text": "Freelance IT project invoice payment"},
        )
        assert r_exp.status_code == 201
        assert r_exp.json()["late"] is False

        # Concurrent decide check (T-SOP-12): v3 succeeds, stale v3 -> 409
        r_dec = await client.post(
            f"/v1/holds/{hold_id}:decide",
            headers={**hdr_no, "Idempotency-Key": "hold-dec-00001"},
            json={"decision": "CONTINUE_AND_REPORT", "reason": "Forward to NCRP", "version": 3},
        )
        assert r_dec.status_code == 200
        assert r_dec.json()["state"] == "CONTINUED_REPORTED"
        assert (
            await client.post(
                f"/v1/holds/{hold_id}:decide",
                headers={**hdr_no, "Idempotency-Key": "hold-dec-stale"},
                json={"decision": "REMOVE", "reason": "Stale", "version": 3},
            )
        ).status_code == 409

        # Advance 40 days -> late sweeper auto-releases using effective_at = auto_release_at (T-SOP-14)
        clock.advance(timedelta(days=40))
        await runtime.tick_once()
        r_after = await client.get(f"/v1/holds/{hold_id}", headers=hdr_no)
        assert r_after.json()["state"] == "AUTO_RELEASED"
        r_tl = await client.get(f"/v1/holds/{hold_id}/timeline", headers=hdr_no)
        auto_evt = next(e for e in r_tl.json() if e["event"] == "hold.auto_released_continuation")
        assert datetime.fromisoformat(auto_evt["effective_at"]) < clock.now()

        # T-SOP-15: STR missing check creates SOP breach & appears in MIS + breaches endpoints
        has_str = await holds_repo.check_str_compliance(
            tenant_id=tenant_a, hold_id=UUID(hold_id), at=clock.now()
        )
        assert has_str is False
        r_mis = await client.get("/v1/reports/sop-mis", headers=hdr_no)
        assert r_mis.json()["auto_released_count"] == 1
        assert r_mis.json()["open_breaches_count"] == 1
        r_br = await client.get("/v1/reports/sop-breaches", headers=hdr_no)
        assert r_br.json()["items"][0]["kind"] == "STR_MISSING_FOR_CONFIRMED_MULE"


async def test_hold_reject_and_pagination_csv_exports() -> None:
    """Exercise :reject, /v1/holds pagination, and CSV sop-breaches export."""
    (
        clock,
        settings,
        _tenant_a,
        analyst_id,
        nodal_id,
        _comp_id,
        _other_id,
        acct_id,
        holds_repo,
        _job_repo,
        app,
        _issued_psp,
    ) = await _setup_b9()

    hdr_an = {"Authorization": f"Bearer {_make_tok(analyst_id, settings, clock)}"}
    hdr_no = {"Authorization": f"Bearer {_make_tok(nodal_id, settings, clock)}"}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        r_prop = await client.post(
            "/v1/holds",
            headers={**hdr_an, "Idempotency-Key": "hold-prop-0002"},
            json={
                "account_id": str(acct_id),
                "scope": "AMOUNT",
                "amount_paise": 150_000,
                "basis": "SUSPECTED_MULE_TRANSACTION",
                "reason_codes": ["ANALYST_JUDGEMENT"],
            },
        )
        assert r_prop.status_code == 201
        hid = r_prop.json()["hold_id"]
        r_rej = await client.post(
            f"/v1/holds/{hid}:reject",
            headers={**hdr_no, "Idempotency-Key": "hold-rej-00002"},
            json={"reason": "Confirmed valid invoice", "version": 1},
        )
        assert r_rej.status_code == 200
        assert r_rej.json()["state"] == "REJECTED_PROPOSAL"
        r_list = await client.get("/v1/holds?limit=1", headers=hdr_no)
        assert r_list.status_code == 200
        assert len(r_list.json()["items"]) == 1
        await holds_repo.check_str_compliance(tenant_id=_tenant_a, hold_id=UUID(hid), at=clock.now())
        r_br_csv = await client.get("/v1/reports/sop-breaches?format=csv", headers=hdr_no)
        assert r_br_csv.status_code == 200
        assert "STR_MISSING_FOR_CONFIRMED_MULE" in r_br_csv.text
        r_mis_csv = await client.get("/v1/reports/sop-mis?format=csv", headers=hdr_no)
        assert "auto_released_count" in r_mis_csv.text


async def test_account_hold_dual_approval_and_lea_override() -> None:
    """T-SOP-09 & T-SOP-10: account-level dual approval and LEA instruction override."""
    (
        clock,
        settings,
        _tenant_a,
        analyst_id,
        nodal_id,
        comp_id,
        _other_id,
        acct_id,
        _holds_repo,
        _job_repo,
        app,
        _issued_psp,
    ) = await _setup_b9()

    hdr_an = {"Authorization": f"Bearer {_make_tok(analyst_id, settings, clock)}"}
    hdr_no = {"Authorization": f"Bearer {_make_tok(nodal_id, settings, clock)}"}
    hdr_co = {"Authorization": f"Bearer {_make_tok(comp_id, settings, clock)}"}

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        r_prop = await client.post(
            "/v1/holds",
            headers={**hdr_an, "Idempotency-Key": "acct-prop-0001"},
            json={
                "account_id": str(acct_id),
                "scope": "ACCOUNT",
                "basis": "SUSPECTED_MULE_ACCOUNT",
                "reason_codes": ["PAYEE_MULE_SCORE_HIGH"],
                "justification": "Verified shell identity with rapid multi-bank pass-through bursts. " * 2,
            },
        )
        assert r_prop.status_code == 201
        hid = r_prop.json()["hold_id"]

        r_ap1 = await client.post(
            f"/v1/holds/{hid}:approve",
            headers={**hdr_no, "Idempotency-Key": "acct-ap1-00001"},
            json={"version": 1},
        )
        assert r_ap1.json()["state"] == "PENDING_SECOND_APPROVAL"

        # Nodal officer alone denied 422 on :second-approve
        assert (
            await client.post(
                f"/v1/holds/{hid}:second-approve",
                headers={**hdr_no, "Idempotency-Key": "acct-ap2-fail1"},
                json={"version": 2},
            )
        ).status_code == 422

        # Compliance officer activates
        r_ap2 = await client.post(
            f"/v1/holds/{hid}:second-approve",
            headers={**hdr_co, "Idempotency-Key": "acct-ap2-00001"},
            json={"version": 2},
        )
        assert r_ap2.json()["state"] == "ACTIVE_AWAITING_EXPLANATION"

        # LEA RELEASE instruction closes hold
        r_lea = await client.post(
            f"/v1/holds/{hid}/lea-instructions",
            headers={**hdr_no, "Idempotency-Key": "acct-lea-00001"},
            json={
                "authority": "Cyber Crime PS",
                "reference_no": "LEA-2026-091",
                "instruction": "RELEASE",
            },
        )
        assert r_lea.status_code == 201
        assert r_lea.json()["state"] == "RELEASED"


async def test_postgres_holds_repo_with_stub_engine() -> None:
    """Exercise PostgresHoldsRepository SQL paths deterministically with stub engine."""
    now = datetime(2026, 12, 4, 10, 0, tzinfo=UTC)
    tid, acct_id, cust_id, cid = uuid4(), uuid4(), uuid4(), uuid4()
    u_proposer, u_nodal = uuid4(), uuid4()
    settings = make_test_settings()
    keyring = AesGcmKeyring(settings.pii_keys, settings.PII_ACTIVE_KID)

    class _FakeRes:
        def __init__(self, rows: list[Any], *, scalar: Any = 1) -> None:
            self._rows = rows
            self._scalar = scalar

        def all(self) -> list[Any]:
            return self._rows

        def first(self) -> Any:
            return self._rows[0] if self._rows else None

        def one(self) -> Any:
            return self._rows[0]

        def scalar_one(self) -> Any:
            return self._scalar

    hold_row = SimpleNamespace(
        id=cid,
        tenant_id=tid,
        case_id=None,
        account_id=acct_id,
        scope="AMOUNT",
        amount_paise=300_000,
        basis="SUSPECTED_MULE_TRANSACTION",
        linked_txn_refs=[],
        reason_codes=["PAYEE_MULE_SCORE_HIGH"],
        justification=None,
        state="PROPOSED",
        sop_version="RBI-KYC-AMEND-DRAFT-2026-09-11",
        proposed_by=str(u_proposer),
        proposed_at=now,
        approved_by=None,
        approved_at=None,
        second_approved_by=None,
        second_approved_at=None,
        placed_at=None,
        notify_due_at=None,
        notified_at=None,
        explanation_due_at=None,
        explanation_received_at=None,
        decision_due_at=None,
        decided_at=None,
        decision=None,
        decided_by=None,
        decision_reason=None,
        decision_notify_due_at=None,
        decision_notified_at=None,
        reference_date=None,
        ncrp_reported_at=None,
        ncrp_ack_ref=None,
        auto_release_at=None,
        max_expiry_at=None,
        released_at=None,
        release_reason=None,
        lea_instruction_id=None,
        next_deadline_at=None,
        next_deadline_kind=None,
        retention_until=None,
        version=1,
        created_at=now,
        updated_at=now,
    )
    active_row = SimpleNamespace(
        **{**hold_row.__dict__, "state": "ACTIVE_AWAITING_EXPLANATION", "placed_at": now, "version": 2}
    )
    acct_row = SimpleNamespace(
        id=acct_id,
        balance_paise=500_000,
        account_type="INDIVIDUAL",
        status="ACTIVE",
        closed_at=None,
        mobile_enc=b"1",
        email_enc=None,
        account_number_enc=keyring.encrypt("998877661111", aad=str(tid).encode("utf-8")),
        customer_id=cust_id,
        preferred_language="en",
        nodal_officer={"name": "Nodal", "email": "n@example", "phone": "1930"},
    )
    audit_prev = SimpleNamespace(seq=0, hash=b"\x00" * 32)
    mis_row = SimpleNamespace(state="ACTIVE_AWAITING_EXPLANATION", scope="AMOUNT", cnt=1, sum_paise=300_000)

    def _make_engine(script: list[_FakeRes]) -> Any:
        it = iter(script)

        class _Conn:
            async def execute(self, *_a: Any, **_kw: Any) -> _FakeRes:
                return next(it)

        class _Tx:
            async def __aenter__(self) -> _Conn:
                return _Conn()

            async def __aexit__(self, *_a: Any) -> None:
                return None

        return SimpleNamespace(begin=_Tx)

    repo = PostgresHoldsRepository(
        engine=_make_engine(
            [
                _FakeRes([]),
                _FakeRes([]),  # tenant_tx
                _FakeRes([acct_row]),  # account
                _FakeRes([]),  # existing acct hold
                _FakeRes([]),  # insert hold
                _FakeRes([]),  # insert event
                _FakeRes([]),  # advisory lock
                _FakeRes([audit_prev]),  # prev audit
                _FakeRes([]),  # insert audit
                _FakeRes([hold_row]),  # select hold
            ]
        ),
        keyring=keyring,
        cursor_signing_key=settings.cursor_signing_key_bytes,
        notice_renderer=NoticeRenderer(),
    )
    actor_p = HoldActor(tid, ActorType.USER, str(u_proposer), u_proposer)
    proposed = await repo.propose_hold(
        ProposeHoldCmd(
            actor=actor_p,
            account_id=acct_id,
            scope=HoldScope.AMOUNT,
            amount_paise=300_000,
            basis=HoldBasis.SUSPECTED_MULE_TRANSACTION,
            linked_txn_refs=(),
            reason_codes=("PAYEE_MULE_SCORE_HIGH",),
            justification=None,
            case_id=None,
            at=now,
        )
    )
    assert proposed.state is HoldState.PROPOSED

    repo._engine = _make_engine(
        [
            _FakeRes([]),
            _FakeRes([]),
            _FakeRes([hold_row]),
            _FakeRes([]),  # sop_breaches lookup (_load_view)
            _FakeRes([acct_row]),
            _FakeRes([active_row]),
            _FakeRes([acct_row]),
            _FakeRes([]),
            _FakeRes([]),
            _FakeRes([]),
            _FakeRes([]),
            _FakeRes([]),
            _FakeRes([audit_prev]),
            _FakeRes([]),
        ]
    )
    actor_n = HoldActor(tid, ActorType.USER, str(u_nodal), u_nodal, roles=frozenset({Role.NODAL_OFFICER}))
    approved, notices = await repo.approve_hold(
        ApproveHoldCmd(actor=actor_n, hold_id=cid, expected_version=1, at=now)
    )
    assert approved.state is HoldState.ACTIVE_AWAITING_EXPLANATION
    assert len(notices) == 1

    repo._engine = _make_engine(
        [
            _FakeRes([]),
            _FakeRes([]),
            _FakeRes([active_row]),
            _FakeRes([]),  # sop_breaches lookup (_load_view)
            _FakeRes([acct_row]),
            _FakeRes([]),  # insert ncrp
            _FakeRes([]),  # insert str job
            _FakeRes([SimpleNamespace(**{**active_row.__dict__, "state": "CONTINUED_REPORTED"})]),
            _FakeRes([acct_row]),
            _FakeRes([]),
            _FakeRes([]),
            _FakeRes([]),
            _FakeRes([]),
            _FakeRes([audit_prev]),
            _FakeRes([]),
        ]
    )
    decided, dec_notices = await repo.decide_hold(
        DecideHoldCmd(
            actor=actor_n,
            hold_id=cid,
            decision=HoldDecision.CONTINUE_AND_REPORT,
            reason="NCRP forwarded",
            expected_version=2,
            released_genuine=False,
            ncrp_ack_ref="NCRP-1",
            at=now + timedelta(days=2),
        )
    )
    assert decided.state is HoldState.CONTINUED_REPORTED
    assert len(dec_notices) == 1

    repo._engine = _make_engine([_FakeRes([]), _FakeRes([]), _FakeRes([mis_row]), _FakeRes([], scalar=2)])
    mis = await repo.get_sop_mis(tenant_id=tid, as_of=now)
    assert mis.active_amount_held_paise == 300_000
    assert mis.open_breaches_count == 2

    # Additional PostgresHoldsRepository stub tests: get_hold, list_holds, get_timeline, list_sop_breaches
    repo._engine = _make_engine([_FakeRes([]), _FakeRes([]), _FakeRes([hold_row])])
    got = await repo.get_hold(tenant_id=tid, hold_id=cid)
    assert got is not None
    assert got.id == cid

    repo._engine = _make_engine([_FakeRes([]), _FakeRes([]), _FakeRes([hold_row])])
    listed = await repo.list_holds(tenant_id=tid, state=HoldState.PROPOSED, limit=10, cursor=None)
    assert len(listed.items) == 1

    ev_row = SimpleNamespace(
        id=uuid4(),
        tenant_id=tid,
        hold_id=cid,
        from_state=None,
        to_state="PROPOSED",
        event="hold.proposed",
        actor_type="USER",
        actor_id=str(u_proposer),
        effective_at=now,
        recorded_at=now,
        details={},
    )
    repo._engine = _make_engine([_FakeRes([]), _FakeRes([]), _FakeRes([hold_row]), _FakeRes([ev_row])])
    tl = await repo.get_hold_timeline(tenant_id=tid, hold_id=cid)
    assert len(tl) == 1

    br_row = SimpleNamespace(
        id=uuid4(),
        tenant_id=tid,
        hold_id=cid,
        kind="DECISION_LATE",
        due_at=now,
        detected_at=now + timedelta(minutes=1),
        lag_seconds=60,
        details={},
        resolved_at=None,
    )
    repo._engine = _make_engine([_FakeRes([]), _FakeRes([]), _FakeRes([br_row])])
    br_page = await repo.list_sop_breaches(tenant_id=tid, limit=10, cursor=None)
    assert len(br_page.items) == 1


async def test_postgres_holds_repo_sweeper_and_ops_stub() -> None:
    """Exercise reject, second-approve, explanation, LEA, notices, STR check, and hold sweeper SQL."""
    now = datetime(2026, 12, 4, 10, 0, tzinfo=UTC)
    tid, acct_id, cust_id, cid = uuid4(), uuid4(), uuid4(), uuid4()
    u_p, u_n, u_c = uuid4(), uuid4(), uuid4()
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

        class _Savepoint:
            # The sweeper wraps each hold in a savepoint; the stub has no rollback to model.
            async def __aenter__(self) -> None:
                return None

            async def __aexit__(self, *_a: Any) -> None:
                return None

        class _C:
            async def execute(self, *_a: Any, **_kw: Any) -> _Res:
                return next(it)

            def begin_nested(self) -> _Savepoint:
                return _Savepoint()

        class _Tx:
            async def __aenter__(self) -> _C:
                return _C()

            async def __aexit__(self, *_a: Any) -> None:
                return None

        return SimpleNamespace(begin=_Tx)

    base = {
        "id": cid,
        "tenant_id": tid,
        "case_id": uuid4(),
        "account_id": acct_id,
        "scope": "ACCOUNT",
        "amount_paise": None,
        "basis": "SUSPECTED_MULE_ACCOUNT",
        "linked_txn_refs": [],
        "reason_codes": ["PAYEE_MULE_SCORE_HIGH"],
        "justification": "X" * 90,
        "state": "PENDING_SECOND_APPROVAL",
        "sop_version": "RBI-KYC-AMEND-DRAFT-2026-09-11",
        "proposed_by": str(u_p),
        "proposed_at": now,
        "approved_by": u_n,
        "approved_at": now,
        "second_approved_by": None,
        "second_approved_at": None,
        "placed_at": now,
        "notify_due_at": now + timedelta(minutes=5),
        "notified_at": None,
        "explanation_due_at": now + timedelta(days=20),
        "explanation_received_at": None,
        "decision_due_at": now + timedelta(days=30),
        "decided_at": None,
        "decision": None,
        "decided_by": None,
        "decision_reason": None,
        "decision_notify_due_at": None,
        "decision_notified_at": None,
        "reference_date": None,
        "ncrp_reported_at": None,
        "ncrp_ack_ref": None,
        "auto_release_at": None,
        "max_expiry_at": now + timedelta(days=60),
        "released_at": None,
        "release_reason": None,
        "lea_instruction_id": None,
        "next_deadline_at": now + timedelta(days=20),
        "next_deadline_kind": "EXPLANATION_WINDOW",
        "retention_until": None,
        "version": 2,
        "created_at": now,
        "updated_at": now,
    }
    p2_row = SimpleNamespace(**base)
    act_row = SimpleNamespace(**{**base, "state": "ACTIVE_AWAITING_EXPLANATION", "version": 3})
    rev_row = SimpleNamespace(**{**base, "state": "UNDER_REVIEW", "version": 4})
    rej_row = SimpleNamespace(**{**base, "state": "REJECTED_PROPOSAL", "version": 3})
    rel_row = SimpleNamespace(**{**base, "state": "RELEASED", "version": 5})
    auto_row = SimpleNamespace(
        **{
            **base,
            "scope": "AMOUNT",
            "amount_paise": 250_000,
            "state": "AUTO_RELEASED",
            "released_at": now + timedelta(days=60),
            "version": 6,
        }
    )
    acct_row = SimpleNamespace(
        closed_at=None,
        mobile_enc=b"1",
        email_enc=None,
        account_number_enc=keyring.encrypt("998877661111", aad=str(tid).encode("utf-8")),
        customer_id=cust_id,
        preferred_language="en",
        nodal_officer={"name": "Nodal", "email": "n@example", "phone": "1930"},
    )
    audit_prev = SimpleNamespace(seq=0, hash=b"\x00" * 32)
    notice_row = SimpleNamespace(
        id=uuid4(),
        tenant_id=tid,
        customer_id=cust_id,
        hold_id=cid,
        decision_id=None,
        template_id="HOLD_PLACED_AMOUNT",
        template_version="1.0.0",
        template_sha256="abc",
        language="en",
        channel=NoticeChannel.IN_APP.value,
        rendered_body_enc=keyring.encrypt("Notice body", aad=str(tid).encode("utf-8")),
        due_at=now,
        sent_at=now,
        delivery_status=NoticeDeliveryStatus.SIMULATED.value,
        created_at=now,
    )
    actor_c = HoldActor(tid, ActorType.USER, str(u_c), u_c, roles=frozenset({Role.COMPLIANCE_OFFICER}))

    repo = PostgresHoldsRepository(
        engine=_eng(
            [
                _Res([]),
                _Res([]),
                _Res([p2_row]),
                _Res([]),  # sop_breaches lookup (_load_view)
                _Res([acct_row]),
                _Res([act_row]),
                _Res([acct_row]),
                _Res([]),
                _Res([]),
                _Res([]),
                _Res([]),
                _Res([]),
                _Res([audit_prev]),
                _Res([]),
            ]
        ),
        keyring=keyring,
        cursor_signing_key=settings.cursor_signing_key_bytes,
    )
    s2, _ = await repo.second_approve_hold(
        ApproveHoldCmd(actor=actor_c, hold_id=cid, expected_version=2, at=now)
    )
    assert s2.state is HoldState.ACTIVE_AWAITING_EXPLANATION

    repo._engine = _eng(
        [
            _Res([]),
            _Res([]),
            _Res([p2_row]),
            _Res([]),  # sop_breaches lookup (_load_view)
            _Res([rej_row]),
            _Res([]),
            _Res([]),
            _Res([audit_prev]),
            _Res([]),
        ]
    )
    rej = await repo.reject_hold(
        RejectHoldCmd(actor=actor_c, hold_id=cid, reason="Invalid", expected_version=2, at=now)
    )
    assert rej.state is HoldState.REJECTED_PROPOSAL

    repo._engine = _eng(
        [
            _Res([]),
            _Res([]),
            _Res([act_row]),
            _Res([]),  # sop_breaches lookup (_load_view)
            _Res([]),
            _Res([rev_row]),
            _Res([]),
            _Res([]),
            _Res([audit_prev]),
            _Res([]),
        ]
    )
    exp_hold, is_late = await repo.record_explanation(
        RecordExplanationCmd(
            actor=actor_c,
            hold_id=cid,
            channel=ExplanationChannel.IN_APP,
            text="Valid proof",
            document_refs=("DOC-1",),
            at=now + timedelta(days=2),
        )
    )
    assert exp_hold.state is HoldState.UNDER_REVIEW
    assert is_late is False

    repo._engine = _eng(
        [
            _Res([]),
            _Res([]),
            _Res([rev_row]),
            _Res([]),  # sop_breaches lookup (_load_view)
            _Res([]),
            _Res([rel_row]),
            _Res([acct_row]),
            _Res([acct_row]),
            _Res([]),
            _Res([]),
            _Res([]),
            _Res([]),
            _Res([audit_prev]),
            _Res([]),
        ]
    )
    lea_hold, _ = await repo.apply_lea_instruction(
        ApplyLeaInstructionCmd(
            actor=actor_c,
            hold_id=cid,
            authority="Cyber Cell",
            reference_no="LEA-9",
            instruction=LeaInstructionType.RELEASE,
            valid_until=None,
            document_ref=None,
            at=now + timedelta(days=3),
        )
    )
    assert lea_hold.state is HoldState.RELEASED

    repo._engine = _eng([_Res([]), _Res([]), _Res([SimpleNamespace(id=cust_id)]), _Res([notice_row])])
    assert len(await repo.list_customer_notices(tenant_id=tid, customer_ref="CIF-1")) == 1

    repo._engine = _eng([_Res([]), _Res([]), _Res([notice_row]), _Res([act_row]), _Res([]), _Res([])])
    await repo.mark_notice_delivered(tenant_id=tid, notice_id=notice_row.id, at=now)

    repo._engine = _eng([_Res([]), _Res([]), _Res([SimpleNamespace(case_id=uuid4())]), _Res([]), _Res([])])
    assert await repo.check_str_compliance(tenant_id=tid, hold_id=cid, at=now) is False

    # Sweep active hold past max_expiry (+65d): records NOTICE_LATE, window elapsed, HOLD_EXCEEDED_MAX
    late_now = now + timedelta(days=65)
    repo._engine = _eng(
        [
            _Res([]),
            _Res([]),
            _Res([SimpleNamespace(id=tid)]),  # platform_tx BANK tenants
            _Res([]),
            _Res([]),
            _Res([act_row]),  # due holds
            _Res([]),  # sop_breaches lookup (_load_view)
            _Res([]),  # NOTICE_LATE breach
            _Res([]),  # update hold UNDER_REVIEW
            _Res([]),
            _Res([]),
            _Res([audit_prev]),
            _Res([]),  # event+audit expl window elapsed
            _Res([]),  # HOLD_EXCEEDED_MAX breach
            _Res([auto_row]),  # update hold AUTO_RELEASED
            _Res([acct_row]),
            _Res([acct_row]),
            _Res([]),
            _Res([]),  # queue auto-release notice + outbox
            _Res([]),
            _Res([]),
            _Res([audit_prev]),
            _Res([]),  # event+audit auto-release
        ]
    )
    assert await repo.sweep_due_holds(now=late_now, limit=10) == 1
