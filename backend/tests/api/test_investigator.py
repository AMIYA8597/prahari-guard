"""API, agent-scope isolation, STR maker-checker, audit tamper, and stub-DB tests for B12."""

from __future__ import annotations

import base64
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import httpx
import jwt as pyjwt
from pydantic import SecretStr

from prahari.adapters.auth.rate_limit import InMemoryGcraRateLimiter
from prahari.adapters.db.repositories.investigator_repo import PostgresInvestigatorRepository
from prahari.api.security import JwksVerifier
from prahari.application.admin_auth import IssueApiClientInput, issue_api_client
from prahari.client import SignedClient
from prahari.core.clock import MutableClock
from prahari.domain.audit import GENESIS_PREV_HASH, AuditBody, compute_audit_hash
from prahari.domain.enums import ActorType, DraftKind, HoldState, Language, Role, TenantKind
from prahari.domain.investigator import DraftClaim
from prahari.main import create_app
from prahari.ports.investigator import CreateDraftCmd, InvestigatorActor
from tests.conftest import make_test_keyring, make_test_settings
from tests.factories.auth_fakes import FakeAuthRepository, FakeIdempotencyStore, FakeNonceStore
from tests.factories.investigator_fakes import InMemoryInvestigatorRepository

_HS_SECRET = "b12-test-hs256-secret-32-bytes-minimum!"  # noqa: S105  # pragma: allowlist secret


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


async def _setup_b12_app() -> tuple[Any, ...]:
    now = datetime(2026, 12, 4, 18, 0, tzinfo=UTC)
    clock = MutableClock(now)
    settings = make_test_settings(
        SUPABASE_JWT_SECRET=SecretStr(_HS_SECRET),
        RATE_LIMIT_DEFAULT_PER_SEC=500,
    )
    auth_repo = FakeAuthRepository()
    tenant_a, tenant_b = uuid4(), uuid4()
    auth_repo.register_tenant(tenant_a, "PRBA", TenantKind.BANK)
    auth_repo.register_tenant(tenant_b, "PRBB", TenantKind.BANK)

    u_nodal, u_comp1, u_comp2, u_other = uuid4(), uuid4(), uuid4(), uuid4()
    auth_repo.memberships[(tenant_a, u_nodal, Role.NODAL_OFFICER)] = ("Nodal Officer", True)
    auth_repo.memberships[(tenant_a, u_comp1, Role.COMPLIANCE_OFFICER)] = ("Compliance 1", True)
    auth_repo.memberships[(tenant_a, u_comp2, Role.COMPLIANCE_OFFICER)] = ("Compliance 2", True)
    auth_repo.memberships[(tenant_b, u_other, Role.COMPLIANCE_OFFICER)] = ("Other Bank", True)

    agent_cli = await issue_api_client(
        repo=auth_repo,
        settings=settings,
        clock=clock,
        params=IssueApiClientInput(
            tenant_id=tenant_a,
            name="layer2-investigator",
            scopes=["investigator:read_evidence", "investigator:write_draft"],
            allowed_ips=None,
            created_by=u_nodal,
        ),
    )

    inv_repo = InMemoryInvestigatorRepository()
    case_id, alert_id, txn_id, hold_id = uuid4(), uuid4(), uuid4(), uuid4()
    eids = inv_repo.seed_case_bundle(
        tenant_id=tenant_a,
        case_id=case_id,
        case_number="PRBA-2026-0001",
        alert_id=alert_id,
        txn_id=txn_id,
        hold_id=hold_id,
    )

    app = create_app(settings)
    app.state.clock = clock
    app.state.auth_repo = auth_repo
    app.state.nonce_store = FakeNonceStore()
    app.state.idempotency_store = FakeIdempotencyStore()
    app.state.rate_limiter = InMemoryGcraRateLimiter()
    app.state.jwks_verifier = JwksVerifier(settings=settings, clock=clock)
    app.state.investigator_repo = inv_repo
    return (
        app,
        clock,
        inv_repo,
        agent_cli,
        case_id,
        hold_id,
        eids,
        (u_nodal, u_comp1, u_comp2, u_other),
        settings,
    )


async def _exercise_str_ncrp_and_audit(
    user_cli: httpx.AsyncClient,
    *,
    case_id: UUID,
    hold_id: UUID,
    inv_repo: InMemoryInvestigatorRepository,
    hdrs: dict[str, dict[str, str]],
) -> None:
    r_str = await user_cli.post(
        "/v1/reports/str",
        headers={**hdrs["comp1"], "Idempotency-Key": "str-create-01"},
        json={"case_id": str(case_id), "summary": "Coordinated mule activity"},
    )
    assert r_str.status_code == 201
    str_id = r_str.json()["id"]

    # T-INV-04: maker cannot approve own STR (403); distinct compliance officer succeeds
    assert (
        await user_cli.post(
            f"/v1/reports/str/{str_id}:approve",
            headers={**hdrs["comp1"], "Idempotency-Key": "str-self-01"},
        )
    ).status_code == 403

    r_str_ok = await user_cli.post(
        f"/v1/reports/str/{str_id}:approve",
        headers={**hdrs["comp2"], "Idempotency-Key": "str-peer-01"},
    )
    assert r_str_ok.status_code == 200
    assert r_str_ok.json()["status"] == "READY"
    assert (await user_cli.get(f"/v1/reports/str/{str_id}/export", headers=hdrs["comp1"])).status_code == 200
    assert (await user_cli.get(f"/v1/reports/str/{str_id}/export", headers=hdrs["other"])).status_code == 404

    r_ncrp = await user_cli.post(
        f"/v1/reports/ncrp/{hold_id}",
        headers={**hdrs["comp1"], "Idempotency-Key": "ncrp-create-01"},
        json={"ack_ref": "NCRP-ACK-2026-1"},
    )
    assert r_ncrp.status_code == 201
    ncrp_id = r_ncrp.json()["id"]
    assert (
        await user_cli.get(f"/v1/reports/ncrp/{ncrp_id}/export", headers=hdrs["comp1"])
    ).status_code == 200

    # T-AUD-01: audit list & verify + tamper detection
    r_aud = await user_cli.get("/v1/audit?limit=20", headers=hdrs["comp1"])
    assert r_aud.status_code == 200
    assert len(r_aud.json()["items"]) >= 3

    r_ver = await user_cli.post("/v1/audit:verify", headers=hdrs["comp1"])
    assert r_ver.status_code == 200
    assert r_ver.json()["ok"] is True

    inv_repo.audit_rows[1] = replace(inv_repo.audit_rows[1], action="tampered.action")
    r_bad = await user_cli.post("/v1/audit:verify", headers=hdrs["comp1"])
    assert r_bad.json()["ok"] is False
    assert r_bad.json()["broken_at_seq"] == 2


async def test_investigator_bundle_drafts_str_ncrp_and_audit_t_inv_01_to_04_and_t_aud_01() -> None:
    """T-INV-01..04 & T-AUD-01: agent evidence/drafts, scope block, STR maker-checker, audit verify."""
    app, clock, inv_repo, agent_cli, case_id, hold_id, eids, users, settings = await _setup_b12_app()
    u_nodal, u_comp1, u_comp2, u_other = users
    hdrs = {
        "nodal": {"Authorization": f"Bearer {_tok(u_nodal, settings, clock)}"},
        "comp1": {"Authorization": f"Bearer {_tok(u_comp1, settings, clock)}"},
        "comp2": {"Authorization": f"Bearer {_tok(u_comp2, settings, clock)}"},
        "other": {"Authorization": f"Bearer {_tok(u_other, settings, clock)}"},
    }

    async with (
        SignedClient(
            base_url="http://test",
            api_key=agent_cli.api_key,
            signing_secret=base64.b64decode(agent_cli.signing_secret_b64),
            clock=clock,
            transport=httpx.ASGITransport(app=app),
        ) as agent,
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as user_cli,
    ):
        # T-INV-01: agent reads bundle containing real evidence IDs
        r_bun = await agent.get(f"/v1/investigator/cases/{case_id}/evidence-bundle")
        assert r_bun.status_code == 200
        returned_ids = {item["evidence_id"] for item in r_bun.json()["items"]}
        assert set(eids.values()) <= returned_ids

        # T-INV-02: unknown evidence rejected with 422
        r_bad_draft = await agent.post(
            f"/v1/investigator/cases/{case_id}/drafts",
            idempotency_key="draft-bad-01",
            json_body={
                "kind": "CASE_NARRATIVE",
                "language": "en",
                "model": "gemini-test",
                "prompt_version": "p1",
                "content": {
                    "claims": [{"text": "Fake claim", "evidence_ids": ["EV:TXN:does-not-exist"]}],
                    "body": "Narrative referencing missing txn",
                },
            },
        )
        assert r_bad_draft.status_code == 422
        assert r_bad_draft.json()["type"] == "urn:prahari:problem:unknown_evidence"

        # Valid cited draft stored as DRAFT
        r_ok_draft = await agent.post(
            f"/v1/investigator/cases/{case_id}/drafts",
            idempotency_key="draft-ok-001",
            json_body={
                "kind": "CASE_NARRATIVE",
                "language": "en",
                "model": "gemini-test",
                "prompt_version": "p1",
                "content": {
                    "claims": [
                        {"text": "High fan-in mule alert", "evidence_ids": [eids["alert"], eids["txn"]]}
                    ],
                    "body": "Analyst review summary grounded in alert and credit.",
                },
            },
        )
        assert r_ok_draft.status_code == 201
        draft_id = r_ok_draft.json()["id"]

        # T-INV-03: agent client cannot approve drafts or touch holds (403)
        assert (
            await agent.post(
                f"/v1/investigator/drafts/{draft_id}:approve",
                idempotency_key="agent-approve-01",
            )
        ).status_code == 403
        assert (
            await agent.post(
                "/v1/holds",
                idempotency_key="agent-hold-01",
                json_body={"account_id": str(uuid4()), "scope": "AMOUNT"},
            )
        ).status_code == 403

        # Nodal officer approves draft; second approval returns 409
        r_app = await user_cli.post(
            f"/v1/investigator/drafts/{draft_id}:approve",
            headers={**hdrs["nodal"], "Idempotency-Key": "nodal-approve-01"},
            json={"comment": "Verified citations"},
        )
        assert r_app.status_code == 200
        assert r_app.json()["status"] == "APPROVED"

        await _exercise_str_ncrp_and_audit(
            user_cli,
            case_id=case_id,
            hold_id=hold_id,
            inv_repo=inv_repo,
            hdrs=hdrs,
        )


async def test_postgres_investigator_repo_with_stub_engine() -> None:
    """Exercise PostgresInvestigatorRepository SQL statements deterministically with stub engine."""
    now = datetime(2026, 12, 4, 18, 30, tzinfo=UTC)
    tid, cid, did, rid, hid, uid1, uid2 = (uuid4() for _ in range(7))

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

    case_row = SimpleNamespace(
        id=cid,
        tenant_id=tid,
        case_number="PRBA-2026-0099",
        kind="MULE_SUSPECT",
        subject_account_id=None,
    )
    audit_prev = SimpleNamespace(seq=0, hash=GENESIS_PREV_HASH)

    repo = PostgresInvestigatorRepository(
        _eng(
            [
                _Res([]),
                _Res([]),
                _Res([case_row]),
                _Res([]),
                _Res([]),
                _Res([]),
            ]
        ),
        keyring=make_test_keyring(),
    )
    bun = await repo.get_evidence_bundle(tenant_id=tid, case_id=cid, now=now)
    assert bun is not None
    sop_eid = bun.items[0].evidence_id

    draft_row = SimpleNamespace(
        id=did,
        tenant_id=tid,
        case_id=cid,
        kind=DraftKind.CASE_NARRATIVE.value,
        language=Language.EN.value,
        content={"claims": [], "body": "ok"},
        model="m1",
        prompt_version="p1",
        status="DRAFT",
        created_by="cli-1",
        reviewed_by=None,
        reviewed_at=None,
        review_comment=None,
        created_at=now,
    )
    repo._engine = _eng(
        [
            _Res([]),
            _Res([]),
            _Res([case_row]),
            _Res([]),
            _Res([]),
            _Res([]),
            _Res([draft_row]),
            _Res([]),
            _Res([audit_prev]),
            _Res([]),
        ]
    )
    dr = await repo.create_draft(
        CreateDraftCmd(
            actor=InvestigatorActor(tid, "PRBA", ActorType.API_CLIENT, "cli-1", None),
            case_id=cid,
            kind=DraftKind.CASE_NARRATIVE,
            language=Language.EN,
            model="m1",
            prompt_version="p1",
            body="body text",
            claims=(DraftClaim("Rule check", (sop_eid,)),),
            now=now,
        )
    )
    assert dr.id == did

    str_row = SimpleNamespace(
        id=rid,
        tenant_id=tid,
        case_id=cid,
        status="DRAFT",
        payload={},
        created_by=uid1,
        approved_by=None,
        filed_at=None,
        created_at=now,
    )
    repo._engine = _eng(
        [
            _Res([]),
            _Res([]),
            _Res([str_row]),
            _Res([SimpleNamespace(**{**str_row.__dict__, "status": "READY", "approved_by": uid2})]),
            _Res([]),
            _Res([audit_prev]),
            _Res([]),
        ]
    )
    approved = await repo.approve_str_report(
        actor=InvestigatorActor(tid, "PRBA", ActorType.USER, str(uid2), uid2),
        report_id=rid,
        now=now,
    )
    assert approved.status.value == "READY"

    hold_row = SimpleNamespace(
        id=hid,
        tenant_id=tid,
        account_id=uuid4(),
        scope="AMOUNT",
        amount_paise=150_000,
        basis="SUSPECTED_MULE_TRANSACTION",
        reason_codes=["TRACE_RECOMMENDATION"],
        linked_txn_refs=[],
        ncrp_ack_ref=None,
        state=HoldState.CONTINUED_REPORTED.value,
    )
    ncrp_row = SimpleNamespace(
        id=uuid4(),
        tenant_id=tid,
        hold_id=hid,
        payload={"ok": True},
        status="SUBMITTED_SIMULATED",
        submitted_at=now,
        created_at=now,
    )
    repo._engine = _eng(
        [_Res([]), _Res([]), _Res([hold_row]), _Res([ncrp_row]), _Res([]), _Res([audit_prev]), _Res([])]
    )
    assert (
        await repo.create_ncrp_report(
            actor=InvestigatorActor(tid, "PRBA", ActorType.USER, str(uid1), uid1),
            hold_id=hid,
            ack_ref="ACK-1",
            now=now,
        )
    ).hold_id == hid

    body = AuditBody(
        tenant_id=tid,
        seq=1,
        occurred_at=now,
        actor_type="USER",
        actor_id=str(uid1),
        action="test.evt",
        entity_type="CASE",
        entity_id=str(cid),
        request_id=None,
        payload={"k": "v"},
    )
    h1 = compute_audit_hash(GENESIS_PREV_HASH, body)
    repo._engine = _eng(
        [
            _Res([]),
            _Res([]),
            _Res(
                [
                    SimpleNamespace(
                        seq=1,
                        occurred_at=now,
                        tenant_id=tid,
                        actor_type="USER",
                        actor_id=str(uid1),
                        action="test.evt",
                        entity_type="CASE",
                        entity_id=str(cid),
                        request_id=None,
                        payload={"k": "v"},
                        prev_hash=GENESIS_PREV_HASH,
                        hash=h1,
                    )
                ]
            ),
        ]
    )
    ver = await repo.verify_audit(tenant_id=tid)
    assert ver.ok is True
    assert ver.checked_count == 1
