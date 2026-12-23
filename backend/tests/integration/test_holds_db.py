"""Integration tests for PostgresHoldsRepository against local Supabase DB + RLS."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from prahari.adapters.db.repositories import holds_repo as holds_mod
from prahari.adapters.db.repositories.dashboard_repo import PostgresDashboardRepository
from prahari.adapters.db.repositories.holds_repo import PostgresHoldsRepository
from prahari.adapters.db.uow import tenant_tx
from prahari.core.crypto import AesGcmKeyring
from prahari.core.errors import ConflictError, NotFoundError
from prahari.core.ids import new_id
from prahari.domain.enums import (
    ActorType,
    HoldBasis,
    HoldDecision,
    HoldScope,
    HoldState,
    LeaInstructionType,
    Role,
)
from prahari.ports.dashboard import DashboardSection
from prahari.ports.holds import (
    ApplyLeaInstructionCmd,
    ApproveHoldCmd,
    DecideHoldCmd,
    HoldActor,
    ProposeHoldCmd,
)
from tests.conftest import make_test_settings


@pytest.mark.integration
async def test_postgres_holds_rls_concurrency_and_sweeper(
    integration_db_url: str, api_engine: AsyncEngine
) -> None:
    """Verify live Postgres hold lifecycle, cross-tenant RLS isolation, and optimistic concurrency."""
    engine = create_async_engine(integration_db_url)
    settings = make_test_settings()
    keyring = AesGcmKeyring(settings.pii_keys, settings.PII_ACTIVE_KID)
    # Superuser `engine` only seeds; the repository runs as the roles production uses (RLS on).
    repo = PostgresHoldsRepository(
        engine=api_engine,
        keyring=keyring,
        cursor_signing_key=settings.cursor_signing_key_bytes,
    )
    t_a, t_b = new_id(), new_id()
    cust_id, acct_id = new_id(), new_id()
    now = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
    proposer, nodal = uuid4(), uuid4()

    try:
        async with engine.begin() as conn:
            for tid, code in [
                (t_a, f"HA_{t_a.hex[-8:].upper()}"),
                (t_b, f"HB_{t_b.hex[-8:].upper()}"),
            ]:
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
                    ":opened, CAST(:prof AS jsonb), 500000, :now, :now)"
                ),
                {
                    "aid": acct_id,
                    "tid": t_a,
                    "cid": cust_id,
                    "enc": keyring.encrypt("998877664321", aad=str(t_a).encode("utf-8")),
                    "bidx": b"\x22" * 32,
                    "opened": now - timedelta(days=30),
                    "prof": '{"expected_monthly_credit_paise":100000,"occupation":"SELF"}',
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


async def _seed_bank_with_account(engine: Any, keyring: AesGcmKeyring, now: datetime) -> tuple[UUID, UUID]:
    tid, cust_id, acct_id = new_id(), new_id(), new_id()
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO prahari.tenants(id, code, name, kind, bank_code, created_at) "
                "VALUES (:id, :code, :code, 'BANK', NULL, :now)"
            ),
            {"id": tid, "code": f"HS_{tid.hex[-8:].upper()}", "now": now},
        )
    async with tenant_tx(engine, tid) as conn:
        await conn.execute(
            text(
                "INSERT INTO prahari.customers(id, tenant_id, external_ref, customer_type, "
                "full_name_enc, mobile_enc, preferred_language, kyc_risk_category, kill_switch_on, "
                "created_at, updated_at) "
                "VALUES (:cid, :tid, 'C-SW', 'INDIVIDUAL', '\\x00', '\\x01', "
                "'en', 'LOW', false, :now, :now)"
            ),
            {"cid": cust_id, "tid": tid, "now": now},
        )
        await conn.execute(
            text(
                "INSERT INTO prahari.accounts(id, tenant_id, customer_id, account_number_enc, "
                "account_bidx, ifsc, account_type, status, opened_at, declared_profile, "
                "balance_paise, created_at, updated_at) "
                "VALUES (:aid, :tid, :cid, :enc, :bidx, 'PRHX0000001', 'INDIVIDUAL', 'ACTIVE', "
                ":opened, CAST(:prof AS jsonb), 500000, :now, :now)"
            ),
            {
                "aid": acct_id,
                "tid": tid,
                "cid": cust_id,
                "enc": keyring.encrypt("998877660001", aad=str(tid).encode("utf-8")),
                "bidx": tid.bytes + tid.bytes,
                "opened": now - timedelta(days=30),
                "prof": '{"expected_monthly_credit_paise":100000,"occupation":"SELF"}',
                "now": now,
            },
        )
    return tid, acct_id


async def _active_hold(repo: PostgresHoldsRepository, tid: UUID, acct_id: UUID, now: datetime) -> Any:
    proposer, nodal = uuid4(), uuid4()
    actor_p = HoldActor(tid, ActorType.USER, str(proposer), proposer, frozenset({Role.ANALYST}))
    actor_n = HoldActor(tid, ActorType.USER, str(nodal), nodal, frozenset({Role.NODAL_OFFICER}))
    hold = await repo.propose_hold(
        ProposeHoldCmd(
            actor=actor_p,
            account_id=acct_id,
            scope=HoldScope.AMOUNT,
            amount_paise=100_000,
            basis=HoldBasis.SUSPECTED_MULE_TRANSACTION,
            linked_txn_refs=("TXN-SW",),
            reason_codes=("PAYEE_MULE_SCORE_HIGH",),
            justification=None,
            case_id=None,
            at=now,
        )
    )
    active, _ = await repo.approve_hold(
        ApproveHoldCmd(actor=actor_n, hold_id=hold.id, expected_version=1, at=now)
    )
    return active, actor_n


async def _breach_kinds(engine: Any, tid: UUID, hold_id: UUID) -> list[str]:
    async with tenant_tx(engine, tid) as conn:
        rows = await conn.execute(
            text("SELECT kind FROM prahari.sop_breaches WHERE tenant_id = :t AND hold_id = :h ORDER BY kind"),
            {"t": tid, "h": hold_id},
        )
        return [str(r.kind) for r in rows]


@pytest.mark.integration
async def test_sweeper_records_each_sop_breach_once_and_expires_lea_holds(
    integration_db_url: str, api_engine: AsyncEngine, worker_engine: AsyncEngine
) -> None:
    """P0 regressions: no duplicate NOTICE_LATE/DECISION_LATE rows across ticks; LEA holds expire."""
    engine = create_async_engine(integration_db_url)
    settings = make_test_settings()
    keyring = AesGcmKeyring(settings.pii_keys, settings.PII_ACTIVE_KID)
    # Superuser `engine` only seeds; the repository runs as the roles production uses (RLS on).
    repo = PostgresHoldsRepository(
        engine=api_engine, keyring=keyring, cursor_signing_key=settings.cursor_signing_key_bytes
    )
    sweeper = PostgresHoldsRepository(
        engine=worker_engine, keyring=keyring, cursor_signing_key=settings.cursor_signing_key_bytes
    )
    now = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
    try:
        tid, acct_id = await _seed_bank_with_account(engine, keyring, now)
        hold, _ = await _active_hold(repo, tid, acct_id, now)
        assert hold.decision_due_at is not None
        assert hold.max_expiry_at is not None

        # Notice never delivered, explanation window elapses, decision deadline missed.
        late = hold.decision_due_at + timedelta(hours=1)
        assert late < hold.max_expiry_at
        for tick in range(3):
            await sweeper.sweep_due_holds(now=late + timedelta(minutes=tick), limit=10_000)

        kinds = await _breach_kinds(engine, tid, hold.id)
        assert kinds.count("NOTICE_LATE") == 1
        assert kinds.count("DECISION_LATE") == 1
        reloaded = await repo.get_hold(tenant_id=tid, hold_id=hold.id)
        assert reloaded is not None
        assert reloaded.state is HoldState.UNDER_REVIEW
        # The next deadline moves on to max expiry instead of re-selecting the breached ones.
        assert reloaded.next_deadline_at == hold.max_expiry_at

        # LEA-directed hold with a validity end date is released once it passes.
        tid2, acct2 = await _seed_bank_with_account(engine, keyring, now)
        hold2, nodal2 = await _active_hold(repo, tid2, acct2, now)
        valid_until = now + timedelta(days=2)
        lea_hold, _ = await repo.apply_lea_instruction(
            ApplyLeaInstructionCmd(
                actor=nodal2,
                hold_id=hold2.id,
                authority="Synthetic Cyber Cell",
                reference_no="LEA-REF-001",
                instruction=LeaInstructionType.CONTINUE_HOLD,
                valid_until=valid_until,
                document_ref=None,
                at=now + timedelta(hours=1),
            )
        )
        assert lea_hold.state is HoldState.LEA_DIRECTED
        await sweeper.sweep_due_holds(now=valid_until + timedelta(minutes=5), limit=10_000)
        expired = await repo.get_hold(tenant_id=tid2, hold_id=hold2.id)
        assert expired is not None
        assert expired.state is HoldState.RELEASED
        assert expired.released_at == valid_until
    finally:
        await engine.dispose()


@pytest.mark.integration
async def test_one_failing_hold_does_not_abort_the_sweep(
    integration_db_url: str,
    api_engine: AsyncEngine,
    worker_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """P2 item 17: a hold that raises is rolled back alone; other tenants' holds are still swept."""
    engine = create_async_engine(integration_db_url)
    settings = make_test_settings()
    keyring = AesGcmKeyring(settings.pii_keys, settings.PII_ACTIVE_KID)
    # Superuser `engine` only seeds; the repository runs as the roles production uses (RLS on).
    repo = PostgresHoldsRepository(
        engine=api_engine, keyring=keyring, cursor_signing_key=settings.cursor_signing_key_bytes
    )
    sweeper = PostgresHoldsRepository(
        engine=worker_engine, keyring=keyring, cursor_signing_key=settings.cursor_signing_key_bytes
    )
    now = datetime(2026, 12, 2, 8, 0, tzinfo=UTC)
    try:
        tid_bad, acct_bad = await _seed_bank_with_account(engine, keyring, now)
        tid_ok, acct_ok = await _seed_bank_with_account(engine, keyring, now)
        bad, _ = await _active_hold(repo, tid_bad, acct_bad, now)
        ok, _ = await _active_hold(repo, tid_ok, acct_ok, now)
        assert ok.decision_due_at is not None

        original = holds_mod._sweep_one_hold

        async def _flaky(*, deps: Any, row: Any, cfg: Any, now: datetime) -> None:
            await original(deps=deps, row=row, cfg=cfg, now=now)
            if row.id == bad.id:
                raise RuntimeError("simulated failure after partial writes")

        monkeypatch.setattr(holds_mod, "_sweep_one_hold", _flaky)
        await sweeper.sweep_due_holds(now=ok.decision_due_at + timedelta(hours=1), limit=10_000)

        # The failing hold's partial writes were rolled back by its savepoint ...
        assert await _breach_kinds(engine, tid_bad, bad.id) == []
        reloaded_bad = await repo.get_hold(tenant_id=tid_bad, hold_id=bad.id)
        assert reloaded_bad is not None
        assert reloaded_bad.version == bad.version
        # ... while the healthy tenant's hold was processed normally.
        assert "DECISION_LATE" in await _breach_kinds(engine, tid_ok, ok.id)
    finally:
        await engine.dispose()


@pytest.mark.integration
async def test_postgres_dashboard_counts_are_tenant_scoped_and_permission_filtered(
    integration_db_url: str, api_engine: AsyncEngine
) -> None:
    """P4 item 29: dashboard counts come from the adapter, as prahari_api, under RLS."""
    engine = create_async_engine(integration_db_url)
    settings = make_test_settings()
    keyring = AesGcmKeyring(settings.pii_keys, settings.PII_ACTIVE_KID)
    repo = PostgresHoldsRepository(
        engine=api_engine, keyring=keyring, cursor_signing_key=settings.cursor_signing_key_bytes
    )
    dashboard = PostgresDashboardRepository(api_engine)
    now = datetime(2026, 12, 3, 8, 0, tzinfo=UTC)
    try:
        tid_a, acct_a = await _seed_bank_with_account(engine, keyring, now)
        tid_b, _ = await _seed_bank_with_account(engine, keyring, now)
        await _active_hold(repo, tid_a, acct_a, now)

        everything = frozenset(DashboardSection)
        a = await dashboard.summarize(tenant_id=tid_a, sections=everything)
        b = await dashboard.summarize(tenant_id=tid_b, sections=everything)
        assert (a.approved_holds, a.proposed_holds, a.mode) == (1, 0, "live")
        assert (b.approved_holds, b.proposed_holds) == (0, 0)
        # Without the holds permission the counters are not even computed.
        no_holds = await dashboard.summarize(tenant_id=tid_a, sections=everything - {DashboardSection.HOLDS})
        assert no_holds.approved_holds == 0
    finally:
        await engine.dispose()
