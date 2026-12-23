"""API, RBAC, worker clustering, and stub-Postgres tests for Phase B11 consortium hub."""

from __future__ import annotations

import base64
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import httpx
import jwt as pyjwt
from pydantic import SecretStr

from prahari.adapters.auth.rate_limit import InMemoryGcraRateLimiter
from prahari.adapters.db.repositories.consortium_repo import PostgresConsortiumRepository
from prahari.api.security import JwksVerifier
from prahari.application.admin_auth import IssueApiClientInput, issue_api_client
from prahari.client import SignedClient
from prahari.core.clock import MutableClock
from prahari.domain.enums import (
    ActorType,
    ClusterRiskLevel,
    ConsortiumLinkType,
    ConsortiumSignal,
    IdentifierType,
    Role,
    TenantKind,
)
from prahari.main import create_app
from prahari.ports.consortium import ConsortiumActor, LinkInput, ShareSignalCmd
from prahari.workers.handlers.builtin import WorkerDeps, build_default_handlers
from prahari.workers.runner import WorkerRuntime
from tests.conftest import make_test_settings
from tests.factories.auth_fakes import FakeAuthRepository, FakeIdempotencyStore, FakeNonceStore
from tests.factories.consortium_fakes import InMemoryConsortiumRepository
from tests.factories.workers_fakes import InMemoryJobQueueRepository

_HS_SECRET = "b11-test-hs256-secret-32-bytes-minimum!"  # noqa: S105  # pragma: allowlist secret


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


async def _build_consortium_app() -> tuple[Any, ...]:
    now = datetime(2026, 12, 4, 16, 0, tzinfo=UTC)
    clock = MutableClock(now)
    settings = make_test_settings(
        SUPABASE_JWT_SECRET=SecretStr(_HS_SECRET),
        RATE_LIMIT_DEFAULT_PER_SEC=500,
    )
    auth_repo = FakeAuthRepository()
    bank_a, bank_b, hub = uuid4(), uuid4(), uuid4()
    auth_repo.register_tenant(bank_a, "PRBA", TenantKind.BANK)
    auth_repo.register_tenant(bank_b, "PRBB", TenantKind.BANK)
    auth_repo.register_tenant(hub, "HUB", TenantKind.CONSORTIUM_HUB)

    u_bank_a, u_hub = uuid4(), uuid4()
    auth_repo.memberships[(bank_a, u_bank_a, Role.ANALYST)] = ("Bank A Analyst", True)
    auth_repo.memberships[(hub, u_hub, Role.CONSORTIUM_OPERATOR)] = ("Hub Operator", True)

    c_share = await issue_api_client(
        repo=auth_repo,
        settings=settings,
        clock=clock,
        params=IssueApiClientInput(
            tenant_id=bank_a,
            name="bank-a-connector",
            scopes=["consortium:share", "consortium:lookup"],
            allowed_ips=None,
            created_by=u_bank_a,
        ),
    )
    c_b_lookup = await issue_api_client(
        repo=auth_repo,
        settings=settings,
        clock=clock,
        params=IssueApiClientInput(
            tenant_id=bank_b,
            name="bank-b-connector",
            scopes=["consortium:lookup"],
            allowed_ips=None,
            created_by=u_bank_a,
        ),
    )

    con_repo = InMemoryConsortiumRepository()
    job_repo = InMemoryJobQueueRepository()
    app = create_app(settings)
    app.state.clock = clock
    app.state.auth_repo = auth_repo
    app.state.nonce_store = FakeNonceStore()
    app.state.idempotency_store = FakeIdempotencyStore()
    app.state.rate_limiter = InMemoryGcraRateLimiter()
    app.state.jwks_verifier = JwksVerifier(settings=settings, clock=clock)
    app.state.consortium_repo = con_repo
    return app, now, clock, con_repo, job_repo, bank_a, c_share, c_b_lookup, u_bank_a, u_hub, settings


async def _exercise_lookup_and_clusters(
    *,
    bank_a_cli: SignedClient,
    bank_b_cli: SignedClient,
    user_cli: httpx.AsyncClient,
    nids: tuple[str, str],
    hdrs: tuple[dict[str, str], dict[str, str]],
) -> None:
    nid1, _ = nids
    hdr_analyst, hdr_hub = hdrs
    r_lk = await bank_b_cli.post(
        "/v1/consortium/lookup",
        json_body={"net_ids": [nid1, "cc" * 32]},
    )
    assert r_lk.status_code == 200
    hits = r_lk.json()["items"]
    assert hits[0]["risk_level"] == "CONFIRMED_MULE"
    assert hits[0]["cluster_id"] is not None
    assert hits[1]["risk_level"] is None

    # T-CON-04: Lookup > 500 rejected cleanly (422)
    assert (
        await bank_b_cli.post(
            "/v1/consortium/lookup",
            json_body={"net_ids": [f"{i:064x}" for i in range(501)]},
        )
    ).status_code == 422

    # Hub operator lists & inspects cluster; Bank analyst gets 403
    assert (await user_cli.get("/v1/consortium/clusters", headers=hdr_analyst)).status_code == 403
    r_cls = await user_cli.get(
        "/v1/consortium/clusters?risk_level=CONFIRMED_MULE",
        headers=hdr_hub,
    )
    assert r_cls.status_code == 200
    cid = r_cls.json()["items"][0]["cluster_id"]

    r_det = await user_cli.get(f"/v1/consortium/clusters/{cid}", headers=hdr_hub)
    assert r_det.status_code == 200
    assert len(r_det.json()["members"]) == 2
    assert (await user_cli.get(f"/v1/consortium/clusters/{uuid4()}", headers=hdr_hub)).status_code == 404

    # T-CON-03 via API: RELEASED_GENUINE lowers risk of nid1
    r_rel = await bank_a_cli.post(
        "/v1/consortium/signals",
        idempotency_key="signal-key-03",
        json_body={
            "key_id": "c1",
            "net_id": nid1,
            "id_type": "VPA",
            "signal": "RELEASED_GENUINE",
        },
    )
    assert r_rel.status_code == 201
    assert Decimal(r_rel.json()["identifier"]["score"]) < Decimal("0.8500")
    # Bank A was the only reporter; its later RELEASED_GENUINE supersedes its own earlier
    # MULE_CONFIRMED (latest opinion per bank, P2 item 20), so the identifier is cleared.
    assert r_rel.json()["identifier"]["risk_level"] == "CLEARED"
    assert Decimal(r_rel.json()["identifier"]["score"]) == Decimal("0.0000")


async def test_consortium_signal_lookup_release_and_hub_clusters_e2e_api() -> None:
    """Share MULE_CONFIRMED + link -> worker cluster -> hub read -> RELEASED_GENUINE lowers risk."""
    (
        app,
        now,
        clock,
        con_repo,
        job_repo,
        bank_a,
        c_share,
        c_b_lookup,
        u_a,
        u_hub,
        settings,
    ) = await _build_consortium_app()
    nid1 = ("aa" * 32).lower()
    nid2 = ("bb" * 32).lower()
    hdr_hub = {"Authorization": f"Bearer {_tok(u_hub, settings, clock)}"}
    hdr_analyst = {"Authorization": f"Bearer {_tok(u_a, settings, clock)}"}

    async with (
        SignedClient(
            base_url="http://test",
            api_key=c_share.api_key,
            signing_secret=base64.b64decode(c_share.signing_secret_b64),
            clock=clock,
            transport=httpx.ASGITransport(app=app),
        ) as bank_a_cli,
        SignedClient(
            base_url="http://test",
            api_key=c_b_lookup.api_key,
            signing_secret=base64.b64decode(c_b_lookup.signing_secret_b64),
            clock=clock,
            transport=httpx.ASGITransport(app=app),
        ) as bank_b_cli,
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as user_cli,
    ):
        # Raw PII in signal rejected (422)
        assert (
            await bank_a_cli.post(
                "/v1/consortium/signals",
                idempotency_key="sig-bad-pii",
                json_body={
                    "key_id": "c1",
                    "net_id": "+919876543210",
                    "id_type": "MOBILE",
                    "signal": "MULE_CONFIRMED",
                },
            )
        ).status_code == 422

        # Share signals for nid1 & nid2 linked by SHARED_DEVICE
        r1 = await bank_a_cli.post(
            "/v1/consortium/signals",
            idempotency_key="signal-key-01",
            json_body={
                "key_id": "c1",
                "net_id": nid1,
                "id_type": "VPA",
                "signal": "MULE_CONFIRMED",
                "evidence_ref": "CASE-1",
                "links": [
                    {
                        "net_id_a": nid1,
                        "net_id_b": nid2,
                        "link_type": "SHARED_DEVICE",
                        "weight": "1.0",
                    }
                ],
            },
        )
        assert r1.status_code == 201
        assert r1.json()["identifier"]["risk_level"] == "CONFIRMED_MULE"

        r2 = await bank_a_cli.post(
            "/v1/consortium/signals",
            idempotency_key="signal-key-02",
            json_body={
                "key_id": "c1",
                "net_id": nid2,
                "id_type": "VPA",
                "signal": "MULE_CONFIRMED",
            },
        )
        assert r2.status_code == 201

        runtime = WorkerRuntime(
            repo=job_repo,
            clock=clock,
            handlers=build_default_handlers(WorkerDeps(clock=clock, consortium_repo=con_repo)),
        )
        job_repo.add_outbox_event(
            tenant_id=bank_a,
            topic="consortium.signal",
            payload={"net_id_hex": nid1},
            occurred_at=now,
        )
        assert (await runtime.tick_once()).jobs_succeeded == 1

        await _exercise_lookup_and_clusters(
            bank_a_cli=bank_a_cli,
            bank_b_cli=bank_b_cli,
            user_cli=user_cli,
            nids=(nid1, nid2),
            hdrs=(hdr_analyst, hdr_hub),
        )


async def test_postgres_consortium_repo_with_stub_engine() -> None:
    """Exercise PostgresConsortiumRepository SQL statements deterministically with stub engine."""
    now = datetime(2026, 12, 4, 16, 30, tzinfo=UTC)
    tid = uuid4()
    cid = uuid4()
    nid1, nid2 = b"\x01" * 32, b"\x02" * 32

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

    ident_row = SimpleNamespace(
        net_id=nid1,
        key_id="c1",
        id_type="VPA",
        risk_level="CONFIRMED_MULE",
        score=Decimal("0.8500"),
        reporting_banks=1,
        first_reported_at=now,
        last_signal_at=now,
        cluster_id=cid,
    )
    audit_prev = SimpleNamespace(seq=0, hash=b"\x00" * 32)
    repo = PostgresConsortiumRepository(
        _eng(
            [
                _Res([]),
                _Res([]),  # consortium_tx
                _Res([]),  # per-identifier advisory lock
                _Res([]),  # insert signal
                _Res(
                    [
                        SimpleNamespace(
                            reporting_tenant_id=tid,
                            signal="MULE_CONFIRMED",
                            score=None,
                            created_at=now,
                        )
                    ]
                ),  # hist signals
                _Res([ident_row]),  # upsert ident
                _Res([]),  # upsert link
                _Res([]),  # insert outbox
                _Res([]),  # adv lock
                _Res([audit_prev]),
                _Res([]),  # audit insert
            ]
        )
    )

    rcpt = await repo.share_signal(
        ShareSignalCmd(
            actor=ConsortiumActor(tid, ActorType.USER, "u1", uuid4()),
            key_id="c1",
            net_id=nid1,
            id_type=IdentifierType.VPA,
            signal=ConsortiumSignal.MULE_CONFIRMED,
            score=None,
            evidence_ref="C-1",
            links=(LinkInput(nid2, nid1, ConsortiumLinkType.SHARED_DEVICE, Decimal("1.0")),),
            now=now,
        )
    )
    assert rcpt.identifier.net_id == nid1

    repo._engine = _eng(
        [
            _Res([]),
            _Res([]),
            _Res(
                [
                    SimpleNamespace(
                        net_id=nid1,
                        risk_level="CONFIRMED_MULE",
                        score=Decimal("0.8500"),
                        reporting_banks=1,
                        cluster_id=cid,
                        mobile_risk_level=None,
                        revoked=False,
                    )
                ]
            ),
        ]
    )
    hits = await repo.lookup_batch(tenant_id=tid, net_ids=[nid1])
    assert len(hits) == 1

    repo._engine = _eng(
        [
            _Res([]),
            _Res([]),
            _Res([ident_row, SimpleNamespace(**{**ident_row.__dict__, "net_id": nid2})]),
            _Res(
                [
                    SimpleNamespace(
                        net_id_a=nid1,
                        net_id_b=nid2,
                        link_type="SHARED_DEVICE",
                        weight=Decimal("1.0"),
                    )
                ]
            ),
            _Res([]),  # delete clusters
            _Res([]),  # insert clusters
            _Res([]),  # update nid1
            _Res([]),  # update nid2
        ]
    )
    clusters = await repo.recompute_clusters(now=now)
    assert len(clusters) == 1

    cluster_row = SimpleNamespace(
        cluster_id=cid,
        size=2,
        confirmed_count=2,
        risk_level=ClusterRiskLevel.CONFIRMED_MULE.value,
        computed_at=now,
    )
    repo._engine = _eng([_Res([]), _Res([]), _Res([cluster_row])])
    listed = await repo.list_clusters(
        risk_level=ClusterRiskLevel.CONFIRMED_MULE,
        limit=10,
        after=(now, cid),
    )
    assert len(listed) == 1

    repo._engine = _eng([_Res([]), _Res([]), _Res([cluster_row]), _Res([ident_row])])
    det = await repo.get_cluster(cluster_id=cid)
    assert det is not None
    assert len(det.members) == 1
