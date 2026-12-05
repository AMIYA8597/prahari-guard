"""Postgres RLS and hub-scope integration tests for Phase B11 consortium hub."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from prahari.adapters.db.repositories.consortium_repo import PostgresConsortiumRepository
from prahari.adapters.db.uow import platform_tx, tenant_tx
from prahari.core.ids import new_id
from prahari.domain.enums import ActorType, ConsortiumLinkType, ConsortiumSignal, IdentifierType
from prahari.ports.consortium import ConsortiumActor, LinkInput, ShareSignalCmd


@pytest.mark.integration
async def test_consortium_rls_and_security_definer_lookup_t_db_08() -> None:
    """T-DB-08: hub tables hidden in tenant scope; prahari.consortium_lookup returns requested ids only."""
    db_url = os.environ.get("TEST_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if not db_url:
        pytest.skip("TEST_DATABASE_URL required for B11 integration test")

    engine = create_async_engine(db_url)
    repo = PostgresConsortiumRepository(engine)
    tid_a = new_id()
    now = datetime(2026, 12, 4, 17, 0, tzinfo=UTC)
    nid1, nid2, nid3 = b"\xa1" * 32, b"\xa2" * 32, b"\xa3" * 32

    try:
        async with platform_tx(engine) as conn:
            await conn.execute(
                text(
                    "INSERT INTO prahari.tenants(id, code, name, kind, bank_code, created_at) "
                    "VALUES (:id, :c, :c, 'BANK', 'PRBA', :now)"
                ),
                {"id": tid_a, "c": f"ta_{tid_a.hex[:6]}", "now": now},
            )

        await repo.share_signal(
            ShareSignalCmd(
                actor=ConsortiumActor(tid_a, ActorType.USER, str(uuid4()), uuid4()),
                key_id="c1",
                net_id=nid1,
                id_type=IdentifierType.VPA,
                signal=ConsortiumSignal.MULE_CONFIRMED,
                score=None,
                evidence_ref="B11-INT-1",
                links=(LinkInput(nid1, nid2, ConsortiumLinkType.SHARED_DEVICE, Decimal("1.0")),),
                now=now,
            )
        )
        await repo.recompute_clusters(now=now)

        # Direct select inside tenant_tx returns 0 rows (RLS denies direct reads on hub tables)
        async with tenant_tx(engine, tid_a) as conn:
            hidden = (await conn.execute(text("SELECT net_id FROM prahari.consortium_identifiers"))).all()
            assert hidden == []

        # Lookup returns nid1 + missing nid3, never unrequested nid2
        hits = await repo.lookup_batch(tenant_id=tid_a, net_ids=[nid1, nid3])
        assert [h.net_id for h in hits] == [nid1, nid3]
        assert hits[0].cluster_id is not None
        assert hits[1].risk_level is None
    finally:
        await engine.dispose()
