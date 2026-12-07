"""Postgres RLS and network-scope integration tests for Phase B10 complaints & trace."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from prahari.adapters.db.repositories.trace_repo import PostgresTraceRepository
from prahari.adapters.db.uow import platform_tx, tenant_tx
from prahari.core.crypto import AesGcmKeyring
from prahari.core.ids import new_id
from prahari.domain.enums import ActorType, TraceStrategy
from prahari.ports.trace import CreateComplaintCmd, TraceActor
from tests.conftest import make_test_settings


@pytest.mark.integration
async def test_cross_bank_trace_and_recommendation_rls() -> None:
    """Verify network-scope trace writes tenant-isolated recommendations visible only to holding bank."""
    db_url = os.environ.get("TEST_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if not db_url:
        pytest.skip("TEST_DATABASE_URL required for B10 integration test")

    engine = create_async_engine(db_url)
    settings = make_test_settings()
    keyring = AesGcmKeyring(settings.pii_keys, settings.PII_ACTIVE_KID)
    repo = PostgresTraceRepository(engine, keyring=keyring)

    t_a, t_b = new_id(), new_id()
    cust_a, cust_b = new_id(), new_id()
    acct_b = new_id()
    rrn = f"4339{int(t_b.hex[-8:], 16) % 100_000_000:08d}"
    now = datetime(2026, 12, 4, 15, 0, tzinfo=UTC)

    try:
        async with platform_tx(engine) as conn:
            for tid, code in ((t_a, f"TA_{t_a.hex[-8:].upper()}"), (t_b, f"TB_{t_b.hex[-8:].upper()}")):
                await conn.execute(
                    text(
                        "INSERT INTO prahari.tenants(id, code, name, kind, bank_code, created_at) "
                        "VALUES (:id, :code, :code, 'BANK', NULL, :now)"
                    ),
                    {"id": tid, "code": code, "now": now},
                )
        async with tenant_tx(engine, t_a) as conn:
            await conn.execute(
                text(
                    "INSERT INTO prahari.customers(id, tenant_id, external_ref, customer_type, "
                    "full_name_enc, is_person_with_disability, preferred_language, "
                    "kyc_risk_category, kill_switch_on, created_at, updated_at) "
                    "VALUES (:cid, :tid, 'C-VA', 'INDIVIDUAL', '\\x00', false, 'en', "
                    "'LOW', false, :now, :now)"
                ),
                {"cid": cust_a, "tid": t_a, "now": now},
            )
        async with tenant_tx(engine, t_b) as conn:
            await conn.execute(
                text(
                    "INSERT INTO prahari.customers(id, tenant_id, external_ref, customer_type, "
                    "full_name_enc, is_person_with_disability, preferred_language, "
                    "kyc_risk_category, kill_switch_on, created_at, updated_at) "
                    "VALUES (:cid, :tid, 'C-MB', 'INDIVIDUAL', '\\x00', false, 'en', "
                    "'LOW', false, :now, :now)"
                ),
                {"cid": cust_b, "tid": t_b, "now": now},
            )
            await conn.execute(
                text(
                    "INSERT INTO prahari.accounts(id, tenant_id, customer_id, account_number_enc, "
                    "account_bidx, ifsc, account_type, status, opened_at, declared_profile, "
                    "balance_paise, created_at, updated_at) "
                    "VALUES (:aid, :tid, :cid, '\\x00', :bidx, 'PRBB0000001', 'INDIVIDUAL', 'ACTIVE', "
                    ":opened, CAST(:prof AS jsonb), 400000, :now, :now)"
                ),
                {
                    "aid": acct_b,
                    "tid": t_b,
                    "cid": cust_b,
                    "bidx": b"\x33" * 32,
                    "opened": now - timedelta(days=10),
                    "prof": '{"expected_monthly_credit_paise":100000,"occupation":"SELF"}',
                    "now": now,
                },
            )
            await conn.execute(
                text(
                    "INSERT INTO prahari.transactions(id, tenant_id, occurred_at, txn_ref, rrn, rail, "
                    "direction, account_id, amount_paise, status, created_at) "
                    "VALUES (:txid, :tid, :occ, 'TX-B10', :rrn, 'UPI', 'CREDIT', "
                    ":aid, 400000, 'COMPLETED', :now)"
                ),
                {
                    "txid": new_id(),
                    "tid": t_b,
                    "occ": now - timedelta(minutes=10),
                    "rrn": rrn,
                    "aid": acct_b,
                    "now": now,
                },
            )

        actor_a = TraceActor(t_a, ActorType.USER, str(uuid4()), uuid4())
        _comp, trace = await repo.create_complaint(
            CreateComplaintCmd(
                actor=actor_a,
                complaint_ref="COMP-INT-1",
                customer_ref="C-VA",
                reported_at=now,
                total_amount_paise=400_000,
                txn_rrns=(rrn,),
                narrative=None,
                strategy=TraceStrategy.HAIRCUT,
                now=now,
            )
        )
        done = await repo.execute_trace(trace_id=trace.id, now=now)
        assert done.total_recoverable_paise == 400_000

        # T-TRC-08: Bank A cannot read Bank B's recommendation
        assert len(await repo.list_recommendations(tenant_id=t_a, trace_id=trace.id)) == 0
        recs_b = await repo.list_recommendations(tenant_id=t_b, trace_id=trace.id)
        assert len(recs_b) == 1
        _rec, hold_id = await repo.accept_recommendation(
            actor=TraceActor(t_b, ActorType.USER, str(uuid4()), uuid4()),
            rec_id=recs_b[0].id,
            now=now,
        )
        assert hold_id is not None
    finally:
        await engine.dispose()
