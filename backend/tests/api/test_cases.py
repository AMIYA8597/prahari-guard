"""API and worker flow tests for Phase B8 mule monitoring, deduplicated alerts, and cases."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import httpx
import jwt as pyjwt
from pydantic import SecretStr

from prahari.adapters.auth.rate_limit import InMemoryGcraRateLimiter
from prahari.adapters.db.repositories.cases_repo import PostgresCasesRepository
from prahari.adapters.features.memory import InMemoryFeatureStore
from prahari.api.security import JwksVerifier
from prahari.core.clock import MutableClock
from prahari.domain.enums import CaseStatus, Role, TenantKind
from prahari.domain.features import MuleFeatureVector
from prahari.domain.scoring import ModelScoreResult
from prahari.main import create_app
from prahari.ports.cases import UpsertMuleEvalCmd
from prahari.ports.feature_store import AccountRegistration, TransactionFeatureEvent
from prahari.workers.handlers.builtin import WorkerDeps, build_default_handlers
from prahari.workers.runner import WorkerRuntime
from tests.conftest import make_test_keyring, make_test_settings
from tests.factories.auth_fakes import FakeAuthRepository, FakeIdempotencyStore, FakeNonceStore
from tests.factories.cases_fakes import InMemoryCasesRepository
from tests.factories.workers_fakes import InMemoryJobQueueRepository

_HS_SECRET = "b8-test-hs256-secret-32-bytes-minimum!!"  # noqa: S105  # pragma: allowlist secret


async def _setup_b8_env() -> tuple[Any, ...]:
    now = datetime(2026, 12, 4, 14, 0, 0, tzinfo=UTC)
    clock = MutableClock(now)
    settings = make_test_settings(
        SUPABASE_JWT_SECRET=SecretStr(_HS_SECRET),
        RATE_LIMIT_DEFAULT_PER_SEC=500,
    )
    auth_repo = FakeAuthRepository()
    tenant_a, tenant_b = uuid4(), uuid4()
    auth_repo.register_tenant(tenant_a, "PRBA", TenantKind.BANK)
    auth_repo.register_tenant(tenant_b, "PRBB", TenantKind.BANK)
    analyst_id, other_id = uuid4(), uuid4()
    auth_repo.memberships[(tenant_a, analyst_id, Role.ANALYST)] = ("Analyst A", True)
    auth_repo.memberships[(tenant_b, other_id, Role.ANALYST)] = ("Analyst B", True)

    feat_store = InMemoryFeatureStore()
    cases_repo = InMemoryCasesRepository(cursor_signing_key=settings.cursor_signing_key_bytes)
    cases_repo.register_member(tenant_a, analyst_id)
    cases_repo.register_member(tenant_b, other_id)
    job_repo = InMemoryJobQueueRepository()
    app = create_app(settings)
    app.state.clock = clock
    app.state.auth_repo = auth_repo
    app.state.nonce_store = FakeNonceStore()
    app.state.idempotency_store = FakeIdempotencyStore()
    app.state.rate_limiter = InMemoryGcraRateLimiter()
    app.state.jwks_verifier = JwksVerifier(settings=settings, clock=clock)
    app.state.feature_store = feat_store
    app.state.cases_repo = cases_repo
    return clock, settings, tenant_a, analyst_id, other_id, feat_store, cases_repo, job_repo, app


def _seed_mule_activity(
    *, feat_store: InMemoryFeatureStore, tenant_id: UUID, acct_id: UUID, now: datetime
) -> None:
    feat_store.register_account(
        AccountRegistration(
            tenant_id=tenant_id,
            account_id=acct_id,
            account_bidx=b"\x10" * 32,
            opened_at=now - timedelta(days=5),
            expected_monthly_credit_paise=200_000,
        )
    )
    for i in range(6):
        feat_store.record_transaction(
            TransactionFeatureEvent(
                tenant_id=tenant_id,
                account_id=acct_id,
                occurred_at=now - timedelta(minutes=45 - i * 3),
                direction="CREDIT",
                amount_paise=500_000,
                counterparty_net_id=bytes([i + 1]) * 32,
                counterparty_bank_code=f"PRB{chr(65 + (i % 4))}",
                device_changed_before=(i == 0),
            )
        )
    feat_store.record_transaction(
        TransactionFeatureEvent(
            tenant_id=tenant_id,
            account_id=acct_id,
            occurred_at=now - timedelta(minutes=5),
            direction="DEBIT",
            amount_paise=2_800_000,
        )
    )


async def test_mule_worker_to_deduped_alert_and_case_lifecycle() -> None:
    """Exercise transaction.ingested -> mule.features.update -> mule-profile -> alert/case API."""
    (
        clock,
        settings,
        tenant_a,
        analyst_id,
        other_id,
        feat_store,
        cases_repo,
        job_repo,
        app,
    ) = await _setup_b8_env()
    now = clock.now()
    acct_id = uuid4()
    _seed_mule_activity(feat_store=feat_store, tenant_id=tenant_a, acct_id=acct_id, now=now)

    runtime = WorkerRuntime(
        repo=job_repo,
        clock=clock,
        handlers=build_default_handlers(
            WorkerDeps(clock=clock, feature_store=feat_store, cases_repo=cases_repo)
        ),
    )

    # First transaction.ingested -> triggers mule score, creates P1 CRITICAL alert & opens case
    job_repo.add_outbox_event(
        tenant_id=tenant_a,
        topic="transaction.ingested",
        payload={"account_id": str(acct_id)},
        occurred_at=now,
    )
    summary1 = await runtime.tick_once()
    assert summary1.jobs_succeeded == 1

    # Second transaction.ingested on SAME IST day updates existing alert score without duplicating alert/case
    clock.advance(timedelta(minutes=10))
    job_repo.add_outbox_event(
        tenant_id=tenant_a,
        topic="transaction.ingested",
        payload={"account_id": str(acct_id)},
        occurred_at=clock.now(),
    )
    await runtime.tick_once()
    assert len(cases_repo.alerts) == 1
    assert len(cases_repo.cases) == 1

    def _tok(uid: UUID) -> str:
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

    hdr_a = {"Authorization": f"Bearer {_tok(analyst_id)}"}
    hdr_b = {"Authorization": f"Bearer {_tok(other_id)}"}

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        r_prof = await client.get(f"/v1/accounts/{acct_id}/mule-profile", headers=hdr_a)
        assert r_prof.status_code == 200
        assert r_prof.json()["score"] > 0.85
        assert r_prof.json()["credits_24h_count"] == 6

        r_alerts = await client.get("/v1/alerts?limit=10", headers=hdr_a)
        assert r_alerts.status_code == 200
        assert len(r_alerts.json()["items"]) == 1
        alert_id = r_alerts.json()["items"][0]["id"]

        r_cases = await client.get("/v1/cases?limit=10", headers=hdr_a)
        assert len(r_cases.json()["items"]) == 1
        case_id = r_cases.json()["items"][0]["id"]

        # Cross-tenant case GET returns 404
        assert (await client.get(f"/v1/cases/{case_id}", headers=hdr_b)).status_code == 404

        # A user from another tenant (or an unknown user) cannot be assigned: 404, case unchanged
        for foreign in (other_id, uuid4()):
            r_foreign = await client.post(
                f"/v1/cases/{case_id}:assign",
                headers={**hdr_a, "Idempotency-Key": f"case-assign-foreign-{foreign}"},
                json={"assignee_user_id": str(foreign), "version": 1},
            )
            assert r_foreign.status_code == 404

        # Assign succeeds on version=1; stale version=1 raises 409
        r_assign = await client.post(
            f"/v1/cases/{case_id}:assign",
            headers={**hdr_a, "Idempotency-Key": "case-assign-001"},
            json={"assignee_user_id": str(analyst_id), "version": 1},
        )
        assert r_assign.status_code == 200
        assert r_assign.json()["status"] == "IN_REVIEW"
        assert r_assign.json()["version"] == 2

        assert (
            await client.post(
                f"/v1/cases/{case_id}:assign",
                headers={**hdr_a, "Idempotency-Key": "case-assign-stale"},
                json={"assignee_user_id": str(analyst_id), "version": 1},
            )
        ).status_code == 409

        # Add analyst note + inspect detail timeline
        assert (
            await client.post(
                f"/v1/cases/{case_id}/notes",
                headers={**hdr_a, "Idempotency-Key": "case-note-0001"},
                json={"body": "Rapid multi-bank layering detected"},
            )
        ).status_code == 201
        r_det = await client.get(f"/v1/cases/{case_id}", headers=hdr_a)
        assert len(r_det.json()["notes"]) == 1

        # Close as CLOSED_CONFIRMED schedules STR check job when no STR draft is READY
        r_close = await client.post(
            f"/v1/cases/{case_id}:close",
            headers={**hdr_a, "Idempotency-Key": "case-close-0001"},
            json={"status": "CLOSED_CONFIRMED", "reason": "Confirmed pass-through mule", "version": 2},
        )
        assert r_close.status_code == 200
        assert r_close.json()["status"] == "CLOSED_CONFIRMED"
        assert r_close.json()["str_missing_check_scheduled"] is True

        # Dismiss alert
        r_dis = await client.post(
            f"/v1/alerts/{alert_id}:dismiss",
            headers={**hdr_a, "Idempotency-Key": "alert-dismiss-01"},
            json={"reason": "Closed via parent case"},
        )
        assert r_dis.json()["status"] == "DISMISSED"


async def test_postgres_cases_repo_with_stub_engine() -> None:
    """Exercise PostgresCasesRepository SQL execution with a deterministic stub engine."""
    now = datetime(2026, 12, 4, 15, 0, tzinfo=UTC)
    tid = uuid4()
    acct_id = uuid4()
    cid = uuid4()

    class _FakeRes:
        def __init__(self, rows: list[Any], *, rowcount: int = 1, scalar: Any = 1) -> None:
            self._rows = rows
            self.rowcount = rowcount
            self._scalar = scalar

        def all(self) -> list[Any]:
            return self._rows

        def first(self) -> Any:
            return self._rows[0] if self._rows else None

        def scalar_one(self) -> Any:
            return self._scalar

    case_row = SimpleNamespace(
        id=cid,
        tenant_id=tid,
        case_number="CASE-000001",
        kind="MULE_SUSPECT",
        status="NEW",
        priority=1,
        assignee_user_id=None,
        subject_account_id=acct_id,
        opened_at=now,
        sla_due_at=now + timedelta(hours=2),
        closed_at=None,
        closure_reason=None,
        version=1,
    )

    queues: list[list[_FakeRes]] = [
        [
            _FakeRes([]),
            _FakeRes([]),
            _FakeRes([]),  # mule_features
            _FakeRes([]),  # mule_scores
            _FakeRes([]),  # open_case lookup
            _FakeRes([], scalar=1),  # tenant_counters
            _FakeRes([]),  # insert cases
            _FakeRes([]),  # insert case_events
            _FakeRes([]),  # audit: advisory lock
            _FakeRes([]),  # audit: previous chain entry
            _FakeRes([]),  # audit: insert case.opened
            _FakeRes([]),  # upsert alerts
            _FakeRes([]),  # insert outbox
        ],
        [
            _FakeRes([]),
            _FakeRes([]),
            _FakeRes([case_row]),
            _FakeRes([]),  # alerts
            _FakeRes([]),  # notes
            _FakeRes([]),  # events
        ],
        [_FakeRes([]), _FakeRes([]), _FakeRes([case_row])],  # list_cases
    ]

    class _StubConn:
        def __init__(self, q: list[_FakeRes]) -> None:
            self._q = q

        async def execute(self, _stmt: Any, _params: Any = None) -> _FakeRes:
            return self._q.pop(0)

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
    pg = PostgresCasesRepository(stub, b"c" * 32, keyring=make_test_keyring())
    prof = await pg.upsert_mule_evaluation(
        UpsertMuleEvalCmd(
            tenant_id=tid,
            account_id=acct_id,
            features=MuleFeatureVector(
                account_age_days=10,
                credits_24h_count=6,
                credits_24h_paise=3_000_000,
                distinct_payers_24h=6,
                distinct_payer_banks_24h=4,
                pass_through_ratio_1h=0.9,
                median_dwell_minutes=10.0,
                credits_30d_paise=3_000_000,
                declared_ratio_30d=15.0,
                dormant_reactivated=False,
                new_device_before_burst=True,
            ),
            score_result=ModelScoreResult(
                score=0.92,
                band="HIGH",
                model_label="baseline_mule@1.0.0",
                top_reasons=("PAYEE_PASS_THROUGH_FAST",),
                fired_indicators=("pass_through_ge_0_8",),
            ),
            evaluated_at=now,
        )
    )
    assert prof.score == 0.92
    detail = await pg.get_case_detail(tenant_id=tid, case_id=cid)
    assert detail is not None
    page = await pg.list_cases(tenant_id=tid, status=None, limit=10, cursor=None)
    assert len(page.items) == 1
    assert CaseStatus.IN_REVIEW is not None
