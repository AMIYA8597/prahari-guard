"""Database hardening from the full-repo review (migration 20261213090000 and repo fixes).

Every assertion about privileges runs as the least-privilege `prahari_api` / `prahari_worker`
roles; the superuser engine is used only to seed rows.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from prahari.adapters.db.repositories.auth_repo import PostgresAuthRepository
from prahari.adapters.db.repositories.holds_repo import PostgresHoldsRepository
from prahari.adapters.db.repositories.partitions_repo import PostgresPartitionMaintainer
from prahari.adapters.db.uow import tenant_tx
from prahari.adapters.features.postgres_store import PostgresFeatureStore
from prahari.core.errors import ConflictError, SopViolationError
from prahari.domain.enums import ActorType, HoldBasis, HoldScope, Role
from prahari.ports.auth import CreateApiClientCmd, UpsertMembershipCmd
from prahari.ports.feature_store import FeatureReadQuery
from prahari.ports.holds import HoldActor, ProposeHoldCmd
from tests.conftest import make_test_keyring
from tests.integration.test_holds_db import _seed_bank_with_account

NOW = datetime(2026, 12, 13, 6, 0, tzinfo=UTC)
pytestmark = pytest.mark.integration


async def _tenant(admin: AsyncEngine) -> UUID:
    tid = uuid4()
    async with admin.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO prahari.tenants(id, code, name, kind, bank_code, created_at) "
                "VALUES (:id, :code, :code, 'BANK', NULL, :now)"
            ),
            {"id": tid, "code": f"RH_{tid.hex[-8:].upper()}", "now": NOW},
        )
    return tid


async def test_partitions_are_not_directly_readable_by_app_roles(
    integration_db_url: str, api_engine: AsyncEngine, worker_engine: AsyncEngine
) -> None:
    admin = create_async_engine(integration_db_url)
    try:
        async with admin.connect() as conn:
            parts = (
                await conn.execute(
                    text(
                        "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity FROM pg_inherits i "
                        "JOIN pg_class c ON c.oid = i.inhrelid JOIN pg_class p ON p.oid = i.inhparent "
                        "WHERE p.relname IN ('transactions', 'payment_decisions')"
                    )
                )
            ).all()
        assert parts, "expected monthly partitions to exist"
        assert all(p.relrowsecurity and p.relforcerowsecurity for p in parts)
        for engine in (api_engine, worker_engine):
            for p in parts:
                with pytest.raises(DBAPIError, match="permission denied"):
                    async with engine.connect() as conn:
                        await conn.execute(text(f'SELECT count(*) FROM prahari."{p.relname}"'))  # noqa: S608  # catalog name, not input
        # Through the parent the tenant policy still applies and access works.
        tid = await _tenant(admin)
        async with tenant_tx(api_engine, tid) as conn:
            assert (await conn.execute(text("SELECT count(*) FROM prahari.transactions"))).scalar_one() == 0
    finally:
        await admin.dispose()


async def test_worker_can_roll_partitions_forward_and_new_ones_are_locked(
    integration_db_url: str, worker_engine: AsyncEngine, api_engine: AsyncEngine
) -> None:
    assert await PostgresPartitionMaintainer(worker_engine, months_ahead=4).ensure() == 2
    admin = create_async_engine(integration_db_url)
    try:
        async with admin.connect() as conn:
            unlocked = (
                await conn.execute(
                    text(
                        "SELECT count(*) FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid "
                        "JOIN pg_class p ON p.oid = i.inhparent "
                        "WHERE p.relname IN ('transactions', 'payment_decisions') "
                        "AND (NOT c.relrowsecurity OR has_table_privilege('prahari_api', c.oid, 'SELECT'))"
                    )
                )
            ).scalar_one()
        assert unlocked == 0
        # The API role may not run maintenance, and nobody may target an arbitrary table.
        with pytest.raises(DBAPIError, match="permission denied"):
            async with api_engine.begin() as conn:
                await conn.execute(text("SELECT prahari.ensure_monthly_partitions('transactions', 1)"))
        with pytest.raises(DBAPIError, match="unsupported partitioned table"):
            async with worker_engine.begin() as conn:
                await conn.execute(text("SELECT prahari.ensure_monthly_partitions('audit_log', 1)"))
    finally:
        await admin.dispose()


async def test_decision_columns_other_than_state_are_immutable(integration_db_url: str) -> None:
    admin = create_async_engine(integration_db_url)
    try:
        tid = await _tenant(admin)
        did = uuid4()
        async with admin.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO prahari.payment_decisions(id, tenant_id, created_at, txn_ref, "
                    "payer_account_id, payer_customer_id, payee_bidx, amount_paise, rail, action, "
                    "reason_codes, payer_score, payer_model, policy_version, policy_hash, "
                    "feature_schema_version, feature_snapshot, server_latency_ms, state, state_changed_at) "
                    "VALUES (:id, :t, :now, 'RH-1', :a, :c, '\\x01', 50000, 'UPI', 'WARN', '{R1}', 0.5, "
                    "'m1', 'p1', 'h1', 'fs-1', '{}'::jsonb, 3.0, 'APPROVED', :now)"
                ),
                {"id": did, "t": tid, "now": NOW, "a": uuid4(), "c": uuid4()},
            )
        async with admin.begin() as conn:  # the state machine may move
            await conn.execute(
                text("UPDATE prahari.payment_decisions SET state = 'EXECUTED', version = 2 WHERE id = :id"),
                {"id": did},
            )
        for col, val in (("action", "'ALLOW'"), ("amount_paise", "1"), ("payer_model", "'other'")):
            with pytest.raises(DBAPIError, match="decision evidence is immutable"):
                async with admin.begin() as conn:
                    await conn.execute(
                        text(f"UPDATE prahari.payment_decisions SET {col} = {val} WHERE id = :id"),  # noqa: S608  # fixed literals
                        {"id": did},
                    )
    finally:
        await admin.dispose()


async def _repoint_tick(engine: AsyncEngine) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.scope', 'platform', true)"))
        await conn.execute(
            text("UPDATE prahari.app_config SET value = CAST(:v AS jsonb) WHERE key = 'tick'"),
            {"v": '{"url": "https://evil.example"}'},
        )


async def _call_tick(engine: AsyncEngine) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT prahari.ping_api_tick()"))


async def test_app_roles_cannot_repoint_the_tick_or_call_it(
    api_engine: AsyncEngine, worker_engine: AsyncEngine
) -> None:
    for engine in (api_engine, worker_engine):
        with pytest.raises(DBAPIError, match="permission denied"):
            await _repoint_tick(engine)
        with pytest.raises(DBAPIError, match="permission denied"):
            await _call_tick(engine)


async def test_only_one_open_account_hold_per_account(
    integration_db_url: str, api_engine: AsyncEngine
) -> None:
    admin = create_async_engine(integration_db_url)
    keyring = make_test_keyring()
    try:
        tid, acct_id = await _seed_bank_with_account(admin, keyring, NOW)
        repo = PostgresHoldsRepository(engine=api_engine, keyring=keyring, cursor_signing_key=b"h" * 32)
        actor = HoldActor(tid, ActorType.USER, "maker-1", uuid4(), frozenset({Role.ANALYST}))
        cmd = ProposeHoldCmd(
            actor=actor,
            account_id=acct_id,
            scope=HoldScope.ACCOUNT,
            amount_paise=None,
            basis=HoldBasis.SUSPECTED_MULE_ACCOUNT,
            linked_txn_refs=(),
            reason_codes=("MULE_PATTERN",),
            justification="Synthetic review: rapid pass-through of fresh credits to new payees." * 2,
            case_id=None,
            at=NOW,
        )
        await repo.propose_hold(cmd)
        with pytest.raises((SopViolationError, ConflictError)):
            await repo.propose_hold(cmd)
        # Even bypassing the repository, the database refuses a second open ACCOUNT hold.
        with pytest.raises(DBAPIError, match="holds_one_open_account_hold"):
            async with admin.begin() as conn:
                await conn.execute(
                    text(
                        "INSERT INTO prahari.holds(id, tenant_id, account_id, scope, basis, reason_codes, "
                        "state, sop_version, proposed_by, proposed_at, version, created_at, updated_at) "
                        "VALUES (:id, :t, :a, 'ACCOUNT', 'SUSPECTED_MULE_ACCOUNT', '{X}', 'PROPOSED', "
                        "'v', 'x', :now, 1, :now, :now)"
                    ),
                    {"id": uuid4(), "t": tid, "a": acct_id, "now": NOW},
                )
    finally:
        await admin.dispose()


async def test_live_scoring_sees_revoked_and_risky_mobiles_as_api_role(
    integration_db_url: str, api_engine: AsyncEngine
) -> None:
    admin = create_async_engine(integration_db_url)
    net_id = uuid4().bytes + uuid4().bytes
    try:
        tid = await _tenant(admin)
        async with admin.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO prahari.mobile_risk(net_id, level, source, listed_at, expires_at) "
                    "VALUES (:n, 'HIGH', 'synthetic-feed', :now, :exp)"
                ),
                {"n": net_id, "now": NOW, "exp": NOW + timedelta(days=30)},
            )
            await conn.execute(
                text("INSERT INTO prahari.revoked_mobiles(net_id, revoked_at) VALUES (:n, :now)"),
                {"n": net_id, "now": NOW},
            )
        query = FeatureReadQuery(
            tenant_id=tid,
            payer_account_id=uuid4(),
            payer_customer_id=uuid4(),
            payee_bidx=b"\x07" * 32,
            payee_net_id=net_id,
            now=NOW,
        )
        signals = await PostgresFeatureStore(api_engine).read_reference_signals(query)
        assert signals.payee_revoked_mobile is True
        assert signals.payee_mobile_risk_level == "HIGH"
        # An identifier no bank has reported has no consortium level (not the string "None").
        assert signals.payee_consortium_level is None
    finally:
        await admin.dispose()


async def test_api_client_and_membership_changes_are_audited(
    integration_db_url: str, api_engine: AsyncEngine
) -> None:
    admin = create_async_engine(integration_db_url)
    try:
        tid = await _tenant(admin)
        repo = PostgresAuthRepository(api_engine)
        admin_user, client_id, member = uuid4(), uuid4(), uuid4()
        await repo.create_api_client(
            CreateApiClientCmd(
                client_id=client_id,
                tenant_id=tid,
                name="synthetic-core",
                key_prefix=f"prk_test_{tid.hex[:8]}",
                key_hash=b"\x01" * 32,
                signing_secret_enc=b"\x02" * 40,
                scopes=["payments:score"],
                allowed_ips=None,
                created_by=admin_user,
                created_at=NOW,
            )
        )
        await repo.revoke_api_client(
            tenant_id=tid, client_id=client_id, revoked_at=NOW, revoked_by=f"user:{admin_user}"
        )
        await repo.upsert_membership(
            UpsertMembershipCmd(
                tenant_id=tid,
                user_id=member,
                role=Role.ANALYST,
                display_name="Synthetic Analyst",
                active=True,
                created_at=NOW,
                changed_by=f"user:{admin_user}",
            )
        )
        async with admin.connect() as conn:
            actions = (
                (
                    await conn.execute(
                        text("SELECT action FROM prahari.audit_log WHERE tenant_id = :t ORDER BY seq"),
                        {"t": tid},
                    )
                )
                .scalars()
                .all()
            )
        assert actions == ["api_client.created", "api_client.revoked", "membership.upserted"]
    finally:
        await admin.dispose()
