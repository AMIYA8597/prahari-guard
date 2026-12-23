"""R13: case-note bodies are encrypted at rest; legacy plaintext is backfilled idempotently."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from prahari.adapters.db.key_rotation import encrypt_legacy_case_notes, rotate_pii_keys
from prahari.adapters.db.repositories.cases_repo import PostgresCasesRepository
from prahari.adapters.db.repositories.investigator_repo import PostgresInvestigatorRepository
from prahari.core.clock import FrozenClock
from prahari.core.crypto import AesGcmKeyring, CryptoTamperError
from prahari.domain.enums import ActorType, CaseKind
from prahari.ports.cases import CaseActor, CreateCaseCmd
from tests.conftest import make_test_keyring, make_test_settings

NOW = datetime(2026, 12, 12, 9, 0, tzinfo=UTC)
NOTE = "Customer Ravi Fictional says mobile 9000000001 was used by the scammer"


async def _tenant(engine: AsyncEngine) -> UUID:
    tid = uuid4()
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO prahari.tenants(id, code, name, kind, bank_code, created_at) "
                "VALUES (:id, :code, :code, 'BANK', NULL, :now)"
            ),
            {"id": tid, "code": f"CN_{tid.hex[-8:].upper()}", "now": NOW},
        )
    return tid


async def _raw_note(engine: AsyncEngine, note_id: UUID) -> tuple[str | None, bytes | None]:
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT body, body_enc FROM prahari.case_notes WHERE id = :id"), {"id": note_id}
            )
        ).one()
    return row.body, (bytes(row.body_enc) if row.body_enc is not None else None)


@pytest.mark.integration
async def test_notes_are_written_encrypted_and_bound_to_their_tenant(
    integration_db_url: str, api_engine: AsyncEngine
) -> None:
    admin = create_async_engine(integration_db_url)
    keyring = make_test_keyring()
    repo = PostgresCasesRepository(api_engine, b"c" * 32, keyring=keyring)
    try:
        tid = await _tenant(admin)
        actor = CaseActor(tid, ActorType.USER, "analyst-1", uuid4())
        case = await repo.create_case(
            CreateCaseCmd(
                actor=actor,
                kind=CaseKind.MULE_SUSPECT,
                priority=2,
                subject_account_id=None,
                alert_id=None,
                initial_note=NOTE,
                at=NOW,
            )
        )
        added = await repo.add_case_note(actor=actor, case_id=case.id, body=NOTE + " (follow-up)", at=NOW)

        body, blob = await _raw_note(admin, added.id)
        assert body is None
        assert blob is not None
        assert NOTE.encode() not in blob
        assert keyring.decrypt_text(blob, aad=str(tid).encode()) == NOTE + " (follow-up)"
        # The ciphertext is bound to its tenant: moved to another tenant it cannot be read.
        with pytest.raises(CryptoTamperError):
            keyring.decrypt_text(blob, aad=str(uuid4()).encode())

        detail = await repo.get_case_detail(tenant_id=tid, case_id=case.id)
        assert detail is not None
        assert sorted(n.body for n in detail[2]) == sorted([NOTE, NOTE + " (follow-up)"])

        inv = PostgresInvestigatorRepository(api_engine, keyring=keyring)
        bundle = await inv.get_evidence_bundle(tenant_id=tid, case_id=case.id, now=NOW)
        assert bundle is not None
        note_bodies = sorted(i.data["body"] for i in bundle.items if i.kind == "NOTE")
        assert note_bodies == sorted([NOTE, NOTE + " (follow-up)"])
    finally:
        await admin.dispose()


@pytest.mark.integration
async def test_legacy_plaintext_notes_are_backfilled_once_audited_and_rotatable(
    integration_db_url: str, worker_engine: AsyncEngine
) -> None:
    admin = create_async_engine(integration_db_url)
    keyring = make_test_keyring()
    clock = FrozenClock(NOW)
    try:
        tid = await _tenant(admin)
        case_id, note_id = uuid4(), uuid4()
        async with admin.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO prahari.cases(id, tenant_id, case_number, kind, status, priority, "
                    "opened_at, sla_due_at) VALUES (:id, :t, :n, 'MULE_SUSPECT', 'NEW', 2, :now, :now)"
                ),
                {"id": case_id, "t": tid, "n": f"LEG-{case_id.hex[:8]}", "now": NOW},
            )
            # A note written before the migration: plaintext body, no ciphertext.
            await conn.execute(
                text(
                    "INSERT INTO prahari.case_notes(id, tenant_id, case_id, author_user_id, body, "
                    "created_at) VALUES (:id, :t, :c, :a, :b, :now)"
                ),
                {"id": note_id, "t": tid, "c": case_id, "a": uuid4(), "b": NOTE, "now": NOW},
            )

        dry = await encrypt_legacy_case_notes(
            worker_engine, keyring=keyring, clock=clock, tenant_id=tid, dry_run=True
        )
        assert dry.notes_encrypted == 1
        assert await _raw_note(admin, note_id) == (NOTE, None)

        first = await encrypt_legacy_case_notes(worker_engine, keyring=keyring, clock=clock, tenant_id=tid)
        second = await encrypt_legacy_case_notes(worker_engine, keyring=keyring, clock=clock, tenant_id=tid)
        assert (first.notes_encrypted, second.notes_encrypted) == (1, 0)

        body, blob = await _raw_note(admin, note_id)
        assert body is None
        assert blob is not None
        assert keyring.decrypt_text(blob, aad=str(tid).encode()) == NOTE

        async with admin.connect() as conn:
            audits = (
                await conn.execute(
                    text(
                        "SELECT payload FROM prahari.audit_log WHERE tenant_id = :t "
                        "AND action = 'crypto.case_notes_encrypted'"
                    ),
                    {"t": tid},
                )
            ).all()
        assert [a.payload["notes_encrypted"] for a in audits] == [1]
        assert NOTE not in str(audits[0].payload)

        # Key rotation now covers case_notes.body_enc.
        rotated_ring = AesGcmKeyring({**make_test_settings().pii_keys, "k9": b"\x39" * 32}, active_kid="k9")
        rep = await rotate_pii_keys(worker_engine, keyring=rotated_ring, clock=clock, tenant_id=tid)
        assert rep.by_table.get("case_notes") == 1
        _, rotated = await _raw_note(admin, note_id)
        assert rotated is not None
        assert rotated_ring.decrypt_text(rotated, aad=str(tid).encode()) == NOTE
        assert rotated.startswith(b"\x02k9")  # kid-prefixed blob: len(kid) + kid + nonce + ciphertext
    finally:
        await admin.dispose()


@pytest.mark.integration
async def test_database_rejects_a_note_with_both_or_neither_body_form(integration_db_url: str) -> None:
    admin = create_async_engine(integration_db_url)
    try:
        tid = await _tenant(admin)
        case_id = uuid4()
        async with admin.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO prahari.cases(id, tenant_id, case_number, kind, status, priority, "
                    "opened_at, sla_due_at) VALUES (:id, :t, :n, 'MULE_SUSPECT', 'NEW', 2, :now, :now)"
                ),
                {"id": case_id, "t": tid, "n": f"CHK-{case_id.hex[:8]}", "now": NOW},
            )
        for body, enc in ((None, None), ("plain", b"\x01")):
            with pytest.raises(Exception, match="case_notes_body_exactly_one"):
                async with admin.begin() as conn:
                    await conn.execute(
                        text(
                            "INSERT INTO prahari.case_notes(id, tenant_id, case_id, author_user_id, "
                            "body, body_enc, created_at) VALUES (:id, :t, :c, :a, :b, :e, :now)"
                        ),
                        {
                            "id": uuid4(),
                            "t": tid,
                            "c": case_id,
                            "a": uuid4(),
                            "b": body,
                            "e": enc,
                            "now": NOW,
                        },
                    )
    finally:
        await admin.dispose()
