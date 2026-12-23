"""Milestone 3 DB migration ordering, optimistic lock, and concurrency consistency tests."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest

from prahari.core.errors import (
    ConflictError,
    SopViolationError,
    ValidationError,
)
from prahari.domain.enums import (
    AccountStatus,
    AccountType,
    ActorType,
    CaseKind,
    HoldBasis,
    HoldScope,
    JobStatus,
)
from prahari.domain.evidence import (
    EvidenceQuarantineStatus,
    assert_download_allowed,
    validate_evidence_upload,
)
from prahari.ports.auth import IdempotencyAcquireCmd, IdempotencyKeyRef
from prahari.ports.cases import CaseActor, CreateCaseCmd
from prahari.ports.evidence import EvidenceAuditActor, EvidenceFileRecord, EvidenceScanUpdate
from prahari.ports.holds import ApproveHoldCmd, HoldActor, ProposeHoldCmd
from prahari.ports.workers import EnqueueJobCmd
from tests.factories.auth_fakes import FakeIdempotencyStore
from tests.factories.cases_fakes import InMemoryCasesRepository
from tests.factories.holds_fakes import FakeAccountMeta, InMemoryHoldsRepository
from tests.factories.workers_fakes import InMemoryJobQueueRepository
from tests.security.test_evidence_files import FakeEvidenceRepository

_REPO_ROOT = Path(__file__).resolve().parents[3]


def test_supabase_migrations_strictly_ordered_and_non_empty() -> None:
    migrations_dir = _REPO_ROOT / "supabase" / "migrations"
    files = sorted(migrations_dir.glob("*.sql"))
    assert len(files) >= 17
    assert "20261205140000_token_revocations.sql" in {f.name for f in files}
    timestamps = [f.name.split("_", 1)[0] for f in files]
    assert timestamps == sorted(timestamps)
    assert len(set(timestamps)) == len(timestamps)
    for f in files:
        content = f.read_text(encoding="utf-8").strip()
        assert len(content) > 50, f"Migration {f.name} unexpectedly small"


async def test_case_and_hold_concurrent_optimistic_lock_conflicts() -> None:
    now = datetime(2026, 12, 5, 11, 0, tzinfo=UTC)
    tid = uuid4()
    u1, u2, u3 = uuid4(), uuid4(), uuid4()

    cases_repo = InMemoryCasesRepository()
    cases_repo.register_member(tid, u2)
    cases_repo.register_member(tid, u3)
    actor = CaseActor(tenant_id=tid, actor_type=ActorType.USER, actor_id=str(u1), user_id=u1)
    acct_id = uuid4()
    created_case = await cases_repo.create_case(
        CreateCaseCmd(
            actor=actor,
            kind=CaseKind.MULE_SUSPECT,
            priority=2,
            subject_account_id=acct_id,
            alert_id=None,
            initial_note="Concurrency check",
            at=now,
        )
    )
    # Concurrent assignments on same expected_version=1 -> exactly one wins, second gets ConflictError
    r1, r2 = await asyncio.gather(
        cases_repo.assign_case(
            actor=actor,
            case_id=created_case.id,
            assignee_user_id=u2,
            expected_version=1,
            at=now,
        ),
        cases_repo.assign_case(
            actor=actor,
            case_id=created_case.id,
            assignee_user_id=u3,
            expected_version=1,
            at=now,
        ),
        return_exceptions=True,
    )
    outcomes = [r1, r2]
    assert sum(1 for o in outcomes if not isinstance(o, Exception)) == 1
    assert sum(1 for o in outcomes if isinstance(o, ConflictError)) == 1

    # Hold maker-checker + concurrent double-approve guard
    holds_repo = InMemoryHoldsRepository(cursor_signing_key=b"k" * 32)
    holds_repo.register_account(
        FakeAccountMeta(
            tenant_id=tid,
            account_id=acct_id,
            customer_id=uuid4(),
            customer_ref="CIF-CONC-1",
            account_number="9900112233",
            account_type=AccountType.INDIVIDUAL,
            status=AccountStatus.ACTIVE,
            balance_paise=500_000,
        )
    )
    proposer = HoldActor(tenant_id=tid, actor_type=ActorType.USER, actor_id=str(u1), user_id=u1)
    approver_a = HoldActor(tenant_id=tid, actor_type=ActorType.USER, actor_id=str(u2), user_id=u2)
    approver_b = HoldActor(tenant_id=tid, actor_type=ActorType.USER, actor_id=str(u3), user_id=u3)
    hold = await holds_repo.propose_hold(
        ProposeHoldCmd(
            actor=proposer,
            case_id=created_case.id,
            account_id=acct_id,
            scope=HoldScope.AMOUNT,
            amount_paise=100_000,
            basis=HoldBasis.SUSPECTED_MULE_TRANSACTION,
            reason_codes=("PAYEE_MULE_RISK",),
            linked_txn_refs=("RRN-123456",),
            justification=None,
            at=now,
        )
    )
    with pytest.raises(SopViolationError):
        await holds_repo.approve_hold(
            ApproveHoldCmd(actor=proposer, hold_id=hold.id, expected_version=1, at=now)
        )

    h1, h2 = await asyncio.gather(
        holds_repo.approve_hold(
            ApproveHoldCmd(actor=approver_a, hold_id=hold.id, expected_version=1, at=now)
        ),
        holds_repo.approve_hold(
            ApproveHoldCmd(actor=approver_b, hold_id=hold.id, expected_version=1, at=now)
        ),
        return_exceptions=True,
    )
    assert sum(1 for o in (h1, h2) if not isinstance(o, Exception)) == 1


async def test_idempotency_conflict_worker_claim_and_evidence_quarantine_transitions() -> None:
    now = datetime(2026, 12, 5, 11, 5, tzinfo=UTC)
    tid = uuid4()

    # 1. Idempotency conflict vs replay
    idem = FakeIdempotencyStore()
    acq1 = await idem.acquire(
        IdempotencyAcquireCmd(
            tenant_id=tid,
            principal_id="u1",
            key="idem-k1",
            method="POST",
            path="/v1/cases",
            request_hash=b"hash-a",
            now=now,
            expires_at=now + timedelta(hours=24),
        )
    )
    assert acq1.outcome == "ACQUIRED"
    acq_conflict = await idem.acquire(
        IdempotencyAcquireCmd(
            tenant_id=tid,
            principal_id="u1",
            key="idem-k1",
            method="POST",
            path="/v1/cases",
            request_hash=b"hash-b",
            now=now,
            expires_at=now + timedelta(hours=24),
        )
    )
    assert acq_conflict.outcome == "CONFLICT"

    await idem.complete(
        IdempotencyKeyRef(tid, "u1", "idem-k1", b"hash-a"),
        response_status=201,
        response_body={"id": "case-1"},
    )
    acq_replay = await idem.acquire(
        IdempotencyAcquireCmd(
            tenant_id=tid,
            principal_id="u1",
            key="idem-k1",
            method="POST",
            path="/v1/cases",
            request_hash=b"hash-a",
            now=now,
            expires_at=now + timedelta(hours=24),
        )
    )
    assert acq_replay.outcome == "REPLAY"
    assert acq_replay.response_status == 201

    # 2. Worker queue claim exclusivity + dead-lettering after max_attempts
    q = InMemoryJobQueueRepository()
    job_id = uuid4()
    enqueued = await q.enqueue_job(
        EnqueueJobCmd(
            id=job_id,
            tenant_id=tid,
            kind="notify.customer",
            payload={"case_id": "c1"},
            max_attempts=2,
            run_at=now,
            created_at=now,
        )
    )
    assert enqueued is True
    claimed_1 = await q.claim_jobs(worker_id="w1", limit=5, now=now)
    claimed_2 = await q.claim_jobs(worker_id="w2", limit=5, now=now)
    assert len(claimed_1) == 1
    assert len(claimed_2) == 0

    await q.mark_job_failed(
        job_id=job_id,
        worker_id="w1",
        next_run_at=now,
        error="transient",
        now=now,
    )
    claimed_retry = await q.claim_jobs(worker_id="w2", limit=5, now=now)
    assert len(claimed_retry) == 1
    await q.mark_job_failed(
        job_id=job_id,
        worker_id="w2",
        next_run_at=None,
        error="permanent",
        now=now,
    )
    assert q.jobs[job_id].status is JobStatus.DEAD

    # 3. Evidence quarantine validation & state transitions
    uid = uuid4()
    case_id = uuid4()
    ev_repo = FakeEvidenceRepository({tid: {case_id}})
    actor = EvidenceAuditActor(
        actor_type=ActorType.USER.value,
        actor_id=str(uid),
        request_id="req-ev-1",
    )
    payload_bytes = b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\n%%EOF"
    with pytest.raises(ValidationError):
        validate_evidence_upload(
            filename="../evil\\receipt.pdf",
            declared_content_type="application/pdf",
            payload=payload_bytes,
        )

    validated = validate_evidence_upload(
        filename="receipt.pdf",
        declared_content_type="application/pdf",
        payload=payload_bytes,
    )
    rec = EvidenceFileRecord(
        id=uuid4(),
        tenant_id=tid,
        case_id=case_id,
        original_filename=validated.original_filename,
        sanitized_filename=validated.sanitized_filename,
        declared_content_type=validated.declared_content_type,
        detected_mime_type=validated.detected_mime_type,
        size_bytes=validated.size_bytes,
        sha256_hex=validated.sha256_hex,
        storage_key=f"{tid}/{case_id}/quarantine/receipt.pdf",
        quarantine_status=EvidenceQuarantineStatus.QUARANTINED,
        scan_engine=None,
        scan_verdict=None,
        rejection_reason=None,
        uploaded_by=str(uid),
        uploaded_at=now,
        scanned_at=None,
        reviewed_by=None,
        reviewed_at=None,
    )
    await ev_repo.create_record(rec, audit_actor=actor)
    assert rec.quarantine_status is EvidenceQuarantineStatus.QUARANTINED
    with pytest.raises(ConflictError):
        assert_download_allowed(rec.quarantine_status)

    upd = await ev_repo.update_scan_status(
        EvidenceScanUpdate(
            tenant_id=tid,
            file_id=rec.id,
            status=EvidenceQuarantineStatus.APPROVED,
            storage_key=f"{tid}/{case_id}/clean/receipt.pdf",
            scan_engine="manual-review",
            scan_verdict="APPROVED_CLEAN",
            rejection_reason=None,
            scanned_at=now,
            reviewed_by=str(uid),
            reviewed_at=now,
            audit_actor=actor,
            audit_action="evidence.scan_approved",
        )
    )
    assert upd is not None
    assert upd.quarantine_status is EvidenceQuarantineStatus.APPROVED
    assert_download_allowed(upd.quarantine_status)
