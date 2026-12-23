"""Postgres RLS, evidence grounding, STR maker-checker, and audit tamper tests for B12."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from prahari.adapters.db.audit import AuditWriteInput, append_audit_entry
from prahari.adapters.db.repositories.investigator_repo import PostgresInvestigatorRepository
from prahari.adapters.db.uow import platform_tx, tenant_tx
from prahari.core.ids import new_id
from prahari.domain.enums import ActorType
from tests.conftest import make_test_keyring


@pytest.mark.integration
async def test_investigator_audit_chain_tamper_detection_t_aud_01(api_engine: AsyncEngine) -> None:
    """T-AUD-01: Valid tenant audit chain verifies; row tamper detected at exact seq."""
    db_url = os.environ.get("TEST_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if not db_url:
        pytest.skip("TEST_DATABASE_URL required for B12 integration test")

    engine = create_async_engine(db_url)
    # Seeding and the deliberate tamper use the superuser; verification runs as prahari_api,
    # the role the /audit:verify endpoint uses, so RLS and grants are exercised.
    repo = PostgresInvestigatorRepository(api_engine, keyring=make_test_keyring())
    tid = new_id()
    now = datetime(2026, 12, 4, 19, 0, tzinfo=UTC)

    try:
        async with platform_tx(engine) as conn:
            await conn.execute(
                text(
                    "INSERT INTO prahari.tenants(id, code, name, kind, bank_code, created_at) "
                    "VALUES (:id, :c, :c, 'BANK', NULL, :now)"
                ),
                {"id": tid, "c": f"TA_{tid.hex[-8:].upper()}", "now": now},
            )

        async with tenant_tx(engine, tid) as conn:
            for idx in range(1, 4):
                await append_audit_entry(
                    conn,
                    AuditWriteInput(
                        tenant_id=tid,
                        occurred_at=now,
                        actor_type=ActorType.USER,
                        actor_id=str(uuid4()),
                        action=f"case.step_{idx}",
                        entity_type="CASE",
                        entity_id=str(tid),
                        request_id=None,
                        payload={"step": idx},
                    ),
                )

        res_ok = await repo.verify_audit(tenant_id=tid)
        assert res_ok.ok is True
        assert res_ok.checked_count == 3
        assert res_ok.next_from_seq is None

        # Bounded windows (P2 item 18): 2 entries, then resume from seq 3 anchored on seq 2.
        w1 = await repo.verify_audit(tenant_id=tid, from_seq=1, limit=2)
        assert (w1.ok, w1.checked_count, w1.next_from_seq) == (True, 2, 3)
        w2 = await repo.verify_audit(tenant_id=tid, from_seq=3, limit=2)
        assert (w2.ok, w2.checked_count, w2.next_from_seq) == (True, 1, None)

        # Simulate direct DB tamper as admin and assert verify_audit pinpoints seq=2
        async with engine.begin() as conn:
            await conn.execute(text("ALTER TABLE prahari.audit_log DISABLE TRIGGER audit_log_append_only"))
            await conn.execute(
                text("UPDATE prahari.audit_log SET action = 'tampered' WHERE tenant_id = :t AND seq = 2"),
                {"t": tid},
            )
            await conn.execute(text("ALTER TABLE prahari.audit_log ENABLE TRIGGER audit_log_append_only"))

        res_bad = await repo.verify_audit(tenant_id=tid)
        assert res_bad.ok is False
        assert res_bad.broken_at_seq == 2
        # A window that starts after the tampered row is anchored on its stored hash and so
        # does not see the change; the window covering it does.
        w_bad = await repo.verify_audit(tenant_id=tid, from_seq=2, limit=1)
        assert (w_bad.ok, w_bad.broken_at_seq) == (False, 2)
    finally:
        await engine.dispose()
