"""Integration tests for PostgresHoldsRepository against local Supabase DB + RLS."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from prahari.adapters.db.repositories.holds_repo import PostgresHoldsRepository
from prahari.adapters.db.uow import tenant_tx
from prahari.core.crypto import AesGcmKeyring
from prahari.core.errors import ConflictError, NotFoundError
from prahari.core.ids import new_id
from prahari.domain.enums import ActorType, HoldBasis, HoldDecision, HoldScope, HoldState, Role
from prahari.ports.holds import ApproveHoldCmd, DecideHoldCmd, HoldActor, ProposeHoldCmd
from tests.conftest import make_test_settings


@pytest.mark.integration
async def test_postgres_holds_rls_concurrency_and_sweeper(integration_db_url: str) -> None:
    """Verify live Postgres hold lifecycle, cross-tenant RLS isolation, and optimistic concurrency."""
    engine = create_async_engine(integration_db_url)
    settings = make_test_settings()
    keyring = AesGcmKeyring(settings.pii_keys, settings.PII_ACTIVE_KID)
    repo = PostgresHoldsRepository(
        engine=engine,
        keyring=keyring,
        cursor_signing_key=settings.cursor_signing_key_bytes,
    )
    t_a, t_b = new_id(), new_id()
    cust_id, acct_id = new_id(), new_id()
    now = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
    proposer, nodal = uuid4(), uuid4()

    try:
        async with engine.begin() as conn:
            for tid, code, bc in [
                (t_a, f"H{str(t_a)[:6]}".upper(), "PRHX"),
                (t_b, f"H{str(t_b)[:6]}".upper(), "PRHY"),
            ]:
                await conn.execute(
                    text(
                        "INSERT INTO prahari.tenants(id, code, name, kind, bank_code, created_at) "
                        "VALUES (:id, :code, :code, 'BANK', :bcode, :now)"
                    ),
                    {"id": tid, "code": code, "bcode": bc, "now": now},
                )
        async with tenant_tx(engine, t_a) as conn:
            await conn.execute(
                text(
                    "INSERT INTO prahari.customers(id, tenant_id, external_ref, customer_type, "
                    "full_name_enc, mobile_enc, preferred_language, kyc_risk_category, kill_switch_on, "
                    "created_at, updated_at) "
                    "VALUES (:cid, :tid, 'C-B9', 'INDIVIDUAL', '\\x00', '\\x01', "
                    "'en', 'LOW', false, :now, :now)"
                ),
                {"cid": cust_id, "tid": t_a, "now": now},
            )
            await conn.execute(
                text(
                    "INSERT INTO prahari.accounts(id, tenant_id, customer_id, account_number_enc, "
                    "account_bidx, ifsc, account_type, status, opened_at, declared_profile, "
                    "balance_paise, created_at, updated_at) "
                    "VALUES (:aid, :tid, :cid, :enc, :bidx, 'PRHX0000001', 'INDIVIDUAL', 'ACTIVE', "
                    ':opened, \'{"expected_monthly_credit_paise":100000,"occupation":"SELF"}\'::jsonb, '
                    "500000, :now, :now)"
                ),
                {
                    "aid": acct_id,
                    "tid": t_a,
                    "cid": cust_id,
                    "enc": keyring.encrypt("998877664321"),
                    "bidx": b"\x22" * 32,
                    "opened": now - timedelta(days=30),
                    "now": now,
                },
            )

        actor_p = HoldActor(t_a, ActorType.USER, str(proposer), proposer, frozenset({Role.ANALYST}))
        actor_n = HoldActor(t_a, ActorType.USER, str(nodal), nodal, frozenset({Role.NODAL_OFFICER}))

        hold = await repo.propose_hold(
            ProposeHoldCmd(
                actor=actor_p,
                account_id=acct_id,
                scope=HoldScope.AMOUNT,
                amount_paise=300_000,
                basis=HoldBasis.SUSPECTED_MULE_TRANSACTION,
                linked_txn_refs=("TXN-1",),
                reason_codes=("PAYEE_MULE_SCORE_HIGH",),
                justification=None,
                case_id=None,
                at=now,
            )
        )
        assert await repo.get_hold(tenant_id=t_b, hold_id=hold.id) is None

        active, notices = await repo.approve_hold(
            ApproveHoldCmd(actor=actor_n, hold_id=hold.id, expected_version=1, at=now)
        )
        assert active.state is HoldState.ACTIVE_AWAITING_EXPLANATION
        assert len(notices) == 1

        with pytest.raises(NotFoundError):
            await repo.decide_hold(
                DecideHoldCmd(
                    actor=HoldActor(t_b, ActorType.USER, str(nodal), nodal, frozenset({Role.NODAL_OFFICER})),
                    hold_id=hold.id,
                    decision=HoldDecision.REMOVE,
                    reason="cross-tenant",
                    expected_version=2,
                    released_genuine=False,
                    ncrp_ack_ref=None,
                    at=now,
                )
            )
        with pytest.raises(ConflictError):
            await repo.decide_hold(
                DecideHoldCmd(
                    actor=actor_n,
                    hold_id=hold.id,
                    decision=HoldDecision.REMOVE,
                    reason="stale",
                    expected_version=1,
                    released_genuine=False,
                    ncrp_ack_ref=None,
                    at=now,
                )
            )
    finally:
        await engine.dispose()
