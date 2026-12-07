"""Postgres RLS, evidence grounding, STR maker-checker, and audit tamper tests for B12."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from prahari.adapters.db.audit import AuditWriteInput, append_audit_entry
from prahari.adapters.db.repositories.investigator_repo import PostgresInvestigatorRepository
from prahari.adapters.db.uow import platform_tx, tenant_tx
from prahari.core.ids import new_id
from prahari.domain.enums import ActorType


@pytest.mark.integration
async def test_investigator_audit_chain_tamper_detection_t_aud_01() -> None:
    """T-AUD-01: Valid tenant audit chain verifies; row tamper detected at exact seq."""
    db_url = os.environ.get("TEST_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if not db_url:
        pytest.skip("TEST_DATABASE_URL required for B12 integration test")

    engine = create_async_engine(db_url)
    repo = PostgresInvestigatorRepository(engine)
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
    finally:
        await engine.dispose()
