"""Milestone 2 deep live-PostgreSQL verification: concurrency, audit, outbox, evidence, roles."""

from __future__ import annotations

import asyncio
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import insert, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine

from prahari.adapters.db import tables
from prahari.adapters.db.audit import AuditWriteInput, append_audit_entry
from prahari.adapters.db.engine import create_db_engine
from prahari.adapters.db.repositories.evidence_repo import PostgresEvidenceRepository
from prahari.adapters.db.repositories.investigator_repo import PostgresInvestigatorRepository
from prahari.adapters.db.repositories.workers_repo import PostgresJobQueueRepository
from prahari.adapters.db.uow import tenant_tx
from prahari.adapters.storage.local_evidence import (
    EICAR_TEST_SIGNATURE,
    FailClosedMalwareScanner,
    LocalQuarantinedEvidenceStore,
)
from prahari.application.evidence.service import EvidenceActor, EvidenceService
from prahari.core.clock import FrozenClock
from prahari.core.errors import ConflictError, NotFoundError, ValidationError
from prahari.core.ids import new_id
from prahari.domain.authz import Principal, permissions_for_roles
from prahari.domain.enums import ActorType, CaseKind, CaseStatus, JobStatus, Role, TenantKind
from prahari.domain.evidence import EvidenceQuarantineStatus
from prahari.ports.evidence import MalwareScannerPort, MalwareScanResult
from prahari.ports.workers import EnqueueJobCmd
from prahari.workers.handlers.builtin import WorkerDeps, build_default_handlers
from prahari.workers.runner import WorkerRuntime
from tests.conftest import make_test_keyring, make_test_settings

pytestmark = pytest.mark.integration

_DEFAULT_ADMIN_URL = (
    "postgresql+asyncpg://postgres:postgres@127.0.0.1:54322/postgres"  # pragma: allowlist secret
)


class _EicarAwareScanner(MalwareScannerPort):
    async def scan_bytes(self, *, filename: str, mime_type: str, payload: bytes) -> MalwareScanResult:
        del filename, mime_type
        if EICAR_TEST_SIGNATURE in payload:
            return MalwareScanResult(
                available=True,
                clean=False,
                engine="m2-av",
                verdict="INFECTED",
                detail="EICAR signature detected",
            )
        return MalwareScanResult(
            available=True,
            clean=True,
            engine="m2-av",
            verdict="CLEAN",
            detail="OK",
        )


def _principal(tenant_id: UUID, user_id: UUID, role: Role, tenant_code: str) -> Principal:
    roles = frozenset({role})
    return Principal(
        kind="USER",
        principal_id=f"user:{user_id}",
        tenant_id=tenant_id,
        tenant_code=tenant_code,
        tenant_kind=TenantKind.BANK,
        roles=roles,
        permissions=frozenset(p.value for p in permissions_for_roles(roles)),
        display_name="M2 Test User",
        user_id=user_id,
        aal="aal2",
    )


async def _seed_two_tenants_and_case(
    admin_url: str,
    now: datetime,
) -> tuple[UUID, UUID, UUID]:
    t_a, t_b, case_a = new_id(), new_id(), new_id()
    eng = create_async_engine(admin_url)
    try:
        async with eng.begin() as conn:
            for tid, prefix in ((t_a, "M2A"), (t_b, "M2B")):
                await conn.execute(
                    text(
                        "INSERT INTO prahari.tenants(id, code, name, kind, bank_code, created_at) "
                        "VALUES (:id, :c, :c, 'BANK', NULL, :now)"
                    ),
                    {"id": tid, "c": f"{prefix}_{tid.hex[-8:].upper()}", "now": now},
                )
            await conn.execute(
                insert(tables.cases).values(
                    id=case_a,
                    tenant_id=t_a,
                    case_number=f"CASE-{case_a.hex[-8:].upper()}",
                    kind=CaseKind.APP_VICTIM.value,
                    status=CaseStatus.NEW.value,
                    priority=1,
                    assignee_user_id=None,
                    subject_account_id=None,
                    opened_at=now,
                    sla_due_at=now + timedelta(days=2),
                    closed_at=None,
                    closure_reason=None,
                    version=1,
                )
            )
    finally:
        await eng.dispose()
    return t_a, t_b, case_a


async def test_m2_concurrent_audit_chain_rollback_and_pooling() -> None:
    """Verify concurrent audit_log appends serialize cleanly and rollbacks leave zero partial state."""
    admin_url = os.environ.get("TEST_DATABASE_URL") or _DEFAULT_ADMIN_URL
    now = datetime(2026, 12, 6, 1, 0, tzinfo=UTC)
    t_a, _t_b, _case_a = await _seed_two_tenants_and_case(admin_url, now)

    settings = make_test_settings(DB_POOL_SIZE=3, DB_MAX_OVERFLOW=2)
    api_engine = create_db_engine(settings)
    inv_repo = PostgresInvestigatorRepository(api_engine, keyring=make_test_keyring())

    async def _append_and_fail() -> None:
        async with tenant_tx(api_engine, t_a) as conn:
            await append_audit_entry(
                conn,
                AuditWriteInput(
                    tenant_id=t_a,
                    occurred_at=now,
                    actor_type=ActorType.USER,
                    actor_id="user-rollback",
                    action="m2.should_rollback",
                    entity_type="TENANT",
                    entity_id=str(t_a),
                    request_id="req-rb",
                    payload={"rb": True},
                ),
            )
            msg = "forced_rollback"
            raise RuntimeError(msg)

    try:

        async def _append_one(idx: int) -> int:
            async with tenant_tx(api_engine, t_a) as conn:
                seq, _ = await append_audit_entry(
                    conn,
                    AuditWriteInput(
                        tenant_id=t_a,
                        occurred_at=now,
                        actor_type=ActorType.USER,
                        actor_id=f"user-{idx}",
                        action=f"m2.concurrent_{idx}",
                        entity_type="TENANT",
                        entity_id=str(t_a),
                        request_id=f"req-{idx}",
                        payload={"idx": idx},
                    ),
                )
                return seq

        # Fire 10 concurrent transactions exceeding DB_POOL_SIZE=3 (exercises pool + advisory lock)
        seqs = await asyncio.gather(*(_append_one(i) for i in range(10)))
        assert sorted(seqs) == list(range(1, 11))

        # Rollback inside tenant_tx after appending audit entry -> zero orphan rows or seq gap
        with pytest.raises(RuntimeError, match="forced_rollback"):
            await _append_and_fail()

        # Next append continues at seq=11 and full chain verifies cleanly
        seq_next = await _append_one(99)
        assert seq_next == 11
        res = await inv_repo.verify_audit(tenant_id=t_a)
        assert res.ok is True
        assert res.checked_count == 11
    finally:
        await api_engine.dispose()


async def test_m2_roles_and_anon_authenticated_boundaries() -> None:
    """Verify anon/authenticated/prahari_readonly/prahari_api cannot bypass prahari schema boundaries."""
    admin_url = os.environ.get("TEST_DATABASE_URL") or _DEFAULT_ADMIN_URL
    eng = create_async_engine(admin_url)
    try:
        async with eng.connect() as conn:
            for role in ("anon", "authenticated"):
                tx = await conn.begin()
                try:
                    await conn.execute(text(f"set local role {role}"))
                    with pytest.raises(DBAPIError):
                        await conn.execute(select(tables.tenants))
                finally:
                    await tx.rollback()

            # prahari_readonly has SELECT only; INSERT/UPDATE/DELETE fail with 42501
            tx_ro = await conn.begin()
            try:
                await conn.execute(text("set local role prahari_readonly"))
                with pytest.raises(DBAPIError):
                    await conn.execute(
                        text("INSERT INTO prahari.app_config(key, value) VALUES ('ro_evil', '{}'::jsonb)")
                    )
            finally:
                await tx_ro.rollback()

            # prahari_api cannot disable audit_log trigger
            tx_api = await conn.begin()
            try:
                await conn.execute(text("set local role prahari_api"))
                with pytest.raises(DBAPIError):
                    await conn.execute(
                        text("ALTER TABLE prahari.audit_log DISABLE TRIGGER audit_log_append_only")
                    )
            finally:
                await tx_api.rollback()
    finally:
        await eng.dispose()


async def test_m2_outbox_retry_dedupe_and_dead_letter_postgres() -> None:
    """Verify outbox relay deduplication, WorkerRuntime retry backoff, and DEAD terminal state."""
    admin_url = os.environ.get("TEST_DATABASE_URL") or _DEFAULT_ADMIN_URL
    now = datetime(2026, 12, 6, 1, 5, tzinfo=UTC)
    t_a, _t_b, _case_a = await _seed_two_tenants_and_case(admin_url, now)

    settings = make_test_settings()
    worker_engine = create_db_engine(settings, worker=True)
    admin_engine = create_async_engine(admin_url)
    repo = PostgresJobQueueRepository(worker_engine)

    try:
        # Drain any unpublished outbox backlog from prior runs on shared Postgres instance
        while await repo.relay_outbox(batch_size=500, subscribers={}, now=now) > 0:
            pass
        outbox_id = new_id()
        async with admin_engine.begin() as conn:
            await conn.execute(
                insert(tables.outbox).values(
                    id=outbox_id,
                    tenant_id=t_a,
                    topic="payment.released",
                    payload={"decision_id": str(new_id())},
                    occurred_at=now,
                    published_at=None,
                    attempts=0,
                )
            )
        subs = {"payment.released": ("audit.emit",)}
        relayed_1 = await repo.relay_outbox(batch_size=50, subscribers=subs, now=now)
        relayed_2 = await repo.relay_outbox(batch_size=50, subscribers=subs, now=now)
        assert relayed_1 >= 1
        assert relayed_2 == 0

        dedupe = f"m2-dedupe-{uuid4()}"
        j_id = new_id()
        assert (
            await repo.enqueue_job(
                EnqueueJobCmd(
                    id=j_id,
                    tenant_id=t_a,
                    kind="m2.failing.job",
                    payload={"x": 1},
                    priority=1,
                    run_at=now,
                    max_attempts=2,
                    dedupe_key=dedupe,
                    created_at=now,
                )
            )
            is True
        )
        assert (
            await repo.enqueue_job(
                EnqueueJobCmd(
                    id=new_id(),
                    tenant_id=t_a,
                    kind="m2.failing.job",
                    payload={"x": 2},
                    priority=1,
                    run_at=now,
                    max_attempts=2,
                    dedupe_key=dedupe,
                    created_at=now,
                )
            )
            is False
        )

        clock = FrozenClock(now)
        handlers = build_default_handlers(WorkerDeps(clock=clock))

        async def _always_fail(_job: object) -> None:
            msg = "simulated downstream sink failure"
            raise ValueError(msg)

        rt = WorkerRuntime(
            repo=repo,
            clock=clock,
            handlers={
                **handlers,
                "m2.failing.job": _always_fail,
                "audit.emit": handlers["consortium.aggregate"],  # any always-succeeding real handler
            },
            worker_id="m2-worker",
            subscribers=subs,
        )
        s1 = await rt.tick_once(batch_size=100)
        assert s1.jobs_retried >= 1

        clock_later = FrozenClock(now + timedelta(minutes=30))
        rt_later = WorkerRuntime(
            repo=repo,
            clock=clock_later,
            handlers={**handlers, "m2.failing.job": _always_fail},
            worker_id="m2-worker",
            subscribers=subs,
        )
        s2 = await rt_later.tick_once(batch_size=100)
        assert s2.jobs_dead >= 1

        async with admin_engine.connect() as conn:
            row = (await conn.execute(select(tables.jobs).where(tables.jobs.c.id == j_id))).one()
            assert row.status == JobStatus.DEAD.value
            assert "ValueError: simulated downstream sink failure" in str(row.last_error)
    finally:
        await worker_engine.dispose()
        await admin_engine.dispose()


async def test_m2_evidence_quarantine_postgres_lifecycle(tmp_path: Path) -> None:
    """Verify QUARANTINED->APPROVED/REJECTED, download guard, SHA-256, and cross-tenant 404."""
    admin_url = os.environ.get("TEST_DATABASE_URL") or _DEFAULT_ADMIN_URL
    now = datetime(2026, 12, 6, 1, 10, tzinfo=UTC)
    t_a, t_b, case_a = await _seed_two_tenants_and_case(admin_url, now)

    api_engine = create_db_engine(make_test_settings())
    repo = PostgresEvidenceRepository(api_engine)
    store = LocalQuarantinedEvidenceStore(tmp_path / "evidence_store")
    clock = FrozenClock(now)
    svc_quarantine = EvidenceService(repo=repo, store=store, scanner=FailClosedMalwareScanner(), clock=clock)
    svc_eicar = EvidenceService(repo=repo, store=store, scanner=_EicarAwareScanner(), clock=clock)

    uid_a, uid_admin_a, uid_admin_b = new_id(), new_id(), new_id()
    actor_a = EvidenceActor(
        principal=_principal(t_a, uid_a, Role.ANALYST, "M2A"),
        actor_type=ActorType.USER.value,
        actor_id=str(uid_a),
        request_id="m2-ev-1",
    )
    admin_a = EvidenceActor(
        principal=_principal(t_a, uid_admin_a, Role.BANK_ADMIN, "M2A"),
        actor_type=ActorType.USER.value,
        actor_id=str(uid_admin_a),
        request_id="m2-ev-2",
    )
    admin_b = EvidenceActor(
        principal=_principal(t_b, uid_admin_b, Role.BANK_ADMIN, "M2B"),
        actor_type=ActorType.USER.value,
        actor_id=str(uid_admin_b),
        request_id="m2-ev-3",
    )

    try:
        # 1. Path traversal rejected; FailClosed scanner -> stays QUARANTINED, download blocked
        payload = b"Synthetic evidence statement for M2 live DB test"
        with pytest.raises(ValidationError):
            await svc_quarantine.upload_evidence(
                actor=actor_a,
                case_id=case_a,
                filename="../statement.txt",
                declared_content_type="text/plain",
                payload=payload,
            )
        q_rec = await svc_quarantine.upload_evidence(
            actor=actor_a,
            case_id=case_a,
            filename="statement.txt",
            declared_content_type="text/plain",
            payload=payload,
        )
        assert q_rec.quarantine_status is EvidenceQuarantineStatus.QUARANTINED
        assert q_rec.sanitized_filename == "statement.txt"
        with pytest.raises(ConflictError):
            await svc_quarantine.download_evidence(tenant_id=t_a, file_id=q_rec.id)

        # Cross-tenant access denied cleanly (NotFoundError -> 404)
        with pytest.raises(NotFoundError):
            await svc_quarantine.download_evidence(tenant_id=t_b, file_id=q_rec.id)
        with pytest.raises(NotFoundError):
            await svc_quarantine.list_case_evidence(tenant_id=t_b, case_id=case_a)
        with pytest.raises(NotFoundError):
            await svc_quarantine.record_scan_verdict(
                actor=admin_b, file_id=q_rec.id, approved=True, reason=None
            )

        # 2. Manual approval promotes to APPROVED and download verifies SHA-256
        approved = await svc_quarantine.record_scan_verdict(
            actor=admin_a, file_id=q_rec.id, approved=True, reason=None
        )
        assert approved.quarantine_status is EvidenceQuarantineStatus.APPROVED
        rec_dl, raw_dl = await svc_quarantine.download_evidence(tenant_id=t_a, file_id=q_rec.id)
        assert raw_dl == payload
        assert rec_dl.sha256_hex == q_rec.sha256_hex

        # 3. EICAR payload -> auto-REJECTED and download blocked
        eicar_rec = await svc_eicar.upload_evidence(
            actor=actor_a,
            case_id=case_a,
            filename="eicar.txt",
            declared_content_type="text/plain",
            payload=EICAR_TEST_SIGNATURE,
        )
        assert eicar_rec.quarantine_status is EvidenceQuarantineStatus.REJECTED
        with pytest.raises(ConflictError):
            await svc_eicar.download_evidence(tenant_id=t_a, file_id=eicar_rec.id)
    finally:
        await api_engine.dispose()
