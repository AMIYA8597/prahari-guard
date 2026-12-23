"""Postgres integration tests for Phase B6 payment decision immutability & RLS (T-PAY-10)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from prahari.adapters.db.repositories.payments_repo import PostgresPaymentsRepository
from prahari.adapters.db.uow import tenant_tx
from prahari.domain.enums import ActorType, DecisionAction, PaymentRail, PaymentState
from prahari.ports.payments import CreateDecisionCommand, PaymentDecisionRecord, PaymentEventRecord


@pytest.mark.integration
async def test_t_pay_10_decision_evidence_immutable_and_rls(
    integration_db_url: str, api_engine: AsyncEngine
) -> None:
    """T-PAY-10: Updating feature_snapshot fails via DB trigger; cross-tenant read returns None.

    The repository runs as `prahari_api` so the cross-tenant read is decided by RLS; the superuser
    engine seeds rows and attempts the tamper (the trigger must stop even the owner).
    """
    engine = create_async_engine(integration_db_url)
    repo = PostgresPaymentsRepository(api_engine, cursor_signing_key=b"c" * 32)
    tenant_a = uuid4()
    tenant_b = uuid4()
    cust_id = uuid4()
    acct_id = uuid4()
    dec_id = uuid4()
    now = datetime(2026, 12, 4, 15, 0, tzinfo=UTC)

    try:
        async with engine.begin() as conn:
            for tid, code in (
                (tenant_a, f"PA_{tenant_a.hex[-8:].upper()}"),
                (tenant_b, f"PB_{tenant_b.hex[-8:].upper()}"),
            ):
                await conn.execute(
                    text(
                        "INSERT INTO prahari.tenants(id, code, name, kind, bank_code, created_at) "
                        "VALUES (:id, :code, :code, 'BANK', NULL, :now)"
                    ),
                    {"id": tid, "code": code, "now": now},
                )
        async with tenant_tx(engine, tenant_a) as conn:
            await conn.execute(
                text(
                    "INSERT INTO prahari.customers(id, tenant_id, external_ref, customer_type, "
                    "full_name_enc, is_person_with_disability, preferred_language, "
                    "kyc_risk_category, kill_switch_on, created_at, updated_at) "
                    "VALUES (:cid, :tid, 'C-IMMUT', 'INDIVIDUAL', '\\x00', "
                    "false, 'en', 'LOW', false, :now, :now)"
                ),
                {"cid": cust_id, "tid": tenant_a, "now": now},
            )
            await conn.execute(
                text(
                    "INSERT INTO prahari.accounts(id, tenant_id, customer_id, account_number_enc, "
                    "account_bidx, ifsc, account_type, status, opened_at, declared_profile, "
                    "balance_paise, created_at, updated_at) "
                    "VALUES (:aid, :tid, :cid, '\\x00', :bidx, 'PRBA0000001', 'INDIVIDUAL', 'ACTIVE', "
                    ":opened, CAST(:prof AS jsonb), 1000000, :now, :now)"
                ),
                {
                    "aid": acct_id,
                    "tid": tenant_a,
                    "cid": cust_id,
                    "bidx": b"\x01" * 32,
                    "opened": now - timedelta(days=30),
                    "prof": '{"expected_monthly_credit_paise":100000,"occupation":"SELF"}',
                    "now": now,
                },
            )

        dec = PaymentDecisionRecord(
            id=dec_id,
            tenant_id=tenant_a,
            created_at=now,
            txn_ref="IMMUT-1",
            payer_account_id=acct_id,
            payer_customer_id=cust_id,
            payee_bidx=b"\x02" * 32,
            payee_net_id=None,
            amount_paise=500_000,
            rail=PaymentRail.UPI,
            action=DecisionAction.ALLOW,
            obligations=(),
            delay_seconds=None,
            reason_codes=(),
            payer_score=0.1,
            payee_score=0.0,
            payer_model="baseline_payer@1.0.0",
            payee_model="fusion_v1",
            policy_version="2026.12.0",
            policy_hash="abc",
            feature_schema_version="fs-1",
            feature_snapshot={"out_count_1h": 0},
            degraded=False,
            server_latency_ms=1.5,
            state=PaymentState.APPROVED,
            state_changed_at=now,
            release_at=None,
            confirm_expires_at=None,
            next_deadline_at=None,
            version=1,
        )
        ev = PaymentEventRecord(
            id=uuid4(),
            tenant_id=tenant_a,
            decision_id=dec_id,
            from_state=None,
            to_state=PaymentState.APPROVED,
            event="scored",
            actor_type=ActorType.USER,
            actor_id="u1",
            effective_at=now,
            recorded_at=now,
            details={},
        )
        created, _ = await repo.save_decision_atomic(
            CreateDecisionCommand(
                decision=dec,
                request_hash=b"\x03" * 32,
                response_body={"decision_id": str(dec_id)},
                initial_event=ev,
                shadow_scores=(),
                audit_actor_type=ActorType.USER,
                audit_actor_id="u1",
                request_id="req-1",
            )
        )
        assert created is True
        assert await repo.get_decision(tenant_id=tenant_b, decision_id=dec_id) is None

        with pytest.raises(DBAPIError):
            async with tenant_tx(engine, tenant_a) as conn:
                await conn.execute(
                    text(
                        "UPDATE prahari.payment_decisions "
                        "SET feature_snapshot = CAST(:snap AS jsonb) WHERE id = :id"
                    ),
                    {"id": dec_id, "snap": '{"tampered":true}'},
                )
    finally:
        await engine.dispose()
