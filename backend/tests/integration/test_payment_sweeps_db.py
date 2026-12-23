"""Real-Postgres regressions for payment deadline sweeps and payee-edge history (P0 items 2 and 5)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from prahari.adapters.db.repositories.payments_repo import PostgresPaymentsRepository
from prahari.adapters.db.repositories.workers_repo import PostgresJobQueueRepository
from prahari.adapters.db.uow import tenant_tx
from prahari.domain.enums import ActorType, DecisionAction, PaymentRail, PaymentState
from prahari.ports.payments import (
    CreateDecisionCommand,
    PaymentDecisionRecord,
    PaymentEventRecord,
    TransitionDecisionCommand,
)

_EMPTY_BYTEA = "'\\x00'"


async def _seed_payment_tenant(engine: Any, now: datetime) -> tuple[UUID, UUID, UUID]:
    tid, cust_id, acct_id = uuid4(), uuid4(), uuid4()
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO prahari.tenants(id, code, name, kind, bank_code, created_at) "
                "VALUES (:id, :code, :code, 'BANK', NULL, :now)"
            ),
            {"id": tid, "code": f"PS_{tid.hex[-8:].upper()}", "now": now},
        )
    async with tenant_tx(engine, tid) as conn:
        await conn.execute(
            text(
                "INSERT INTO prahari.customers(id, tenant_id, external_ref, customer_type, "
                "full_name_enc, is_person_with_disability, preferred_language, "
                "kyc_risk_category, kill_switch_on, created_at, updated_at) "
                "VALUES (:cid, :tid, 'C-SWP', 'INDIVIDUAL', :blob, "
                "false, 'en', 'LOW', false, :now, :now)"
            ),
            {"cid": cust_id, "tid": tid, "now": now, "blob": b"\0"},
        )
        await conn.execute(
            text(
                "INSERT INTO prahari.accounts(id, tenant_id, customer_id, account_number_enc, "
                "account_bidx, ifsc, account_type, status, opened_at, declared_profile, "
                "balance_paise, created_at, updated_at) "
                "VALUES (:aid, :tid, :cid, :blob, :bidx, 'PRBA0000001', 'INDIVIDUAL', "
                "'ACTIVE', :opened, CAST(:prof AS jsonb), 1000000, :now, :now)"
            ),
            {
                "aid": acct_id,
                "tid": tid,
                "cid": cust_id,
                "bidx": tid.bytes * 2,
                "blob": b"\0",
                "opened": now - timedelta(days=30),
                "prof": '{"expected_monthly_credit_paise":100000,"occupation":"SELF"}',
                "now": now,
            },
        )
    return tid, cust_id, acct_id


def _decision(
    *,
    ids: tuple[UUID, UUID, UUID],
    now: datetime,
    state: PaymentState,
    due: datetime | None,
) -> PaymentDecisionRecord:
    tid, cust_id, acct_id = ids
    action = DecisionAction.HOLD_FOR_REVIEW if state is PaymentState.UNDER_REVIEW else DecisionAction.ALLOW
    return PaymentDecisionRecord(
        id=uuid4(),
        tenant_id=tid,
        created_at=now,
        txn_ref=f"SWP-{uuid4().hex[:8]}",
        payer_account_id=acct_id,
        payer_customer_id=cust_id,
        payee_bidx=b"\x07" * 32,
        payee_net_id=None,
        amount_paise=250_000,
        rail=PaymentRail.UPI,
        action=action,
        obligations=(),
        delay_seconds=None,
        reason_codes=(),
        payer_score=0.5,
        payee_score=0.0,
        payer_model="baseline_payer@1.0.0",
        payee_model="fusion_v1",
        policy_version="2026.12.0",
        policy_hash="abc",
        feature_schema_version="fs-1",
        feature_snapshot={"out_count_1h": 0},
        degraded=False,
        server_latency_ms=1.0,
        state=state,
        state_changed_at=now,
        release_at=None,
        confirm_expires_at=None,
        next_deadline_at=due,
        version=1,
    )


def _event(
    dec_id: UUID, tid: UUID, frm: PaymentState | None, to: PaymentState, at: datetime
) -> PaymentEventRecord:
    return PaymentEventRecord(
        id=uuid4(),
        tenant_id=tid,
        decision_id=dec_id,
        from_state=frm,
        to_state=to,
        event="scored" if frm is None else "outcome_executed",
        actor_type=ActorType.API_CLIENT,
        actor_id="c1",
        effective_at=at,
        recorded_at=at,
        details={},
    )


async def _save(repo: PostgresPaymentsRepository, dec: PaymentDecisionRecord) -> None:
    created, _ = await repo.save_decision_atomic(
        CreateDecisionCommand(
            decision=dec,
            request_hash=uuid4().bytes * 2,
            response_body={"decision_id": str(dec.id)},
            initial_event=_event(dec.id, dec.tenant_id, None, dec.state, dec.created_at),
            shadow_scores=(),
            audit_actor_type=ActorType.API_CLIENT,
            audit_actor_id="c1",
            request_id=None,
        )
    )
    assert created is True


@pytest.mark.integration
async def test_review_sla_sweep_and_payee_edge_upsert_on_execution(
    integration_db_url: str, api_engine: AsyncEngine, worker_engine: AsyncEngine
) -> None:
    """UNDER_REVIEW expires (fail closed) after its SLA; EXECUTED payments accumulate in payee_edges.

    Request-path writes run as `prahari_api`, the sweep as `prahari_worker`; superuser only seeds.
    """
    engine = create_async_engine(integration_db_url)
    repo = PostgresPaymentsRepository(api_engine, cursor_signing_key=b"c" * 32)
    workers = PostgresJobQueueRepository(worker_engine)
    now = datetime(2026, 12, 4, 15, 0, tzinfo=UTC)
    try:
        ids = await _seed_payment_tenant(engine, now)
        tid, _, acct_id = ids
        due = now + timedelta(hours=2)
        review = _decision(ids=ids, now=now, state=PaymentState.UNDER_REVIEW, due=due)
        await _save(repo, review)

        await workers.sweep_due_payments(now=due - timedelta(minutes=1))
        still = await repo.get_decision(tenant_id=tid, decision_id=review.id)
        assert still is not None
        assert still.state is PaymentState.UNDER_REVIEW

        await workers.sweep_due_payments(now=due + timedelta(minutes=1))
        expired = await repo.get_decision(tenant_id=tid, decision_id=review.id)
        assert expired is not None
        assert expired.state is PaymentState.EXPIRED
        assert expired.next_deadline_at is None

        executed_at = now + timedelta(minutes=5)
        for _ in range(2):
            approved = _decision(ids=ids, now=now, state=PaymentState.APPROVED, due=None)
            await _save(repo, approved)
            await repo.transition_decision(
                TransitionDecisionCommand(
                    tenant_id=tid,
                    decision_id=approved.id,
                    expected_version=1,
                    to_state=PaymentState.EXECUTED,
                    state_changed_at=executed_at,
                    release_at=None,
                    confirm_expires_at=None,
                    next_deadline_at=None,
                    event_record=_event(
                        approved.id, tid, PaymentState.APPROVED, PaymentState.EXECUTED, executed_at
                    ),
                    outbox_topic=None,
                    outbox_payload={},
                    request_id=None,
                )
            )
        async with tenant_tx(engine, tid) as conn:
            edge = (
                await conn.execute(
                    text(
                        "SELECT payment_count, total_paise FROM prahari.payee_edges "
                        "WHERE tenant_id = :t AND payer_account_id = :a"
                    ),
                    {"t": tid, "a": acct_id},
                )
            ).one()
        assert int(edge.payment_count) == 2
        assert int(edge.total_paise) == 500_000
    finally:
        await engine.dispose()
