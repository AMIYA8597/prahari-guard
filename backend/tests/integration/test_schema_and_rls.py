"""Integration tests T-DB-01 through T-DB-08 and immutability checks."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

import pytest
from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Integer,
    LargeBinary,
    Numeric,
    SmallInteger,
    Text,
    delete,
    insert,
    select,
    text,
    update,
)
from sqlalchemy.dialects.postgresql import ARRAY, CIDR, JSONB, UUID
from sqlalchemy.exc import DBAPIError

from prahari.adapters.db import tables
from prahari.domain import enums
from prahari.domain.evidence import EvidenceQuarantineStatus
from tests.factories.db_rows import (
    BASE_TIME,
    SEED_TENANT_PRBA,
    SEED_TENANT_PRBB,
    det_bytes,
    det_uuid,
    insert_tenant_fixture_bundle,
)

pytestmark = pytest.mark.integration

TENANT_SCOPED_TABLES = [
    tables.memberships,
    tables.api_clients,
    tables.tenant_counters,
    tables.customers,
    tables.trusted_contacts,
    tables.accounts,
    tables.account_vpas,
    tables.liquidity_events,
    tables.payee_edges,
    tables.transactions,
    tables.transaction_refs,
    tables.payment_decisions,
    tables.payment_decision_refs,
    tables.payment_events,
    tables.policies,
    tables.shadow_scores,
    tables.mule_features,
    tables.mule_scores,
    tables.alerts,
    tables.cases,
    tables.case_notes,
    tables.case_events,
    tables.holds,
    tables.hold_events,
    tables.hold_explanations,
    tables.lea_instructions,
    tables.notices,
    tables.sop_breaches,
    tables.complaints,
    tables.trace_recommendations,
    tables.ai_drafts,
    tables.str_reports,
    tables.ncrp_reports,
    tables.idempotency_keys,
    tables.evidence_files,
]

ENUM_COLUMN_MAP: dict[tuple[str, str], type[StrEnum]] = {
    ("tenants", "kind"): enums.TenantKind,
    ("memberships", "role"): enums.Role,
    ("api_clients", "status"): enums.ApiClientStatus,
    ("customers", "customer_type"): enums.CustomerType,
    ("customers", "preferred_language"): enums.Language,
    ("customers", "kyc_risk_category"): enums.KycRiskCategory,
    ("accounts", "account_type"): enums.AccountType,
    ("accounts", "status"): enums.AccountStatus,
    ("liquidity_events", "kind"): enums.LiquidityEventKind,
    ("transactions", "rail"): enums.PaymentRail,
    ("transactions", "direction"): enums.TxnDirection,
    ("transactions", "counterparty_kind"): enums.CounterpartyKind,
    ("transactions", "channel"): enums.TxnChannel,
    ("transactions", "status"): enums.TxnStatus,
    ("payment_decisions", "action"): enums.DecisionAction,
    ("payment_decisions", "state"): enums.PaymentState,
    ("payment_events", "actor_type"): enums.ActorType,
    ("policies", "status"): enums.PolicyStatus,
    ("models", "kind"): enums.ModelKind,
    ("models", "format"): enums.ModelFormat,
    ("models", "status"): enums.ModelStatus,
    ("mobile_risk", "level"): enums.MobileRiskLevel,
    ("consortium_identifiers", "id_type"): enums.IdentifierType,
    ("consortium_identifiers", "risk_level"): enums.ConsortiumRiskLevel,
    ("consortium_signals", "signal"): enums.ConsortiumSignal,
    ("consortium_links", "link_type"): enums.ConsortiumLinkType,
    ("consortium_clusters", "risk_level"): enums.ClusterRiskLevel,
    ("alerts", "kind"): enums.AlertKind,
    ("alerts", "severity"): enums.AlertSeverity,
    ("alerts", "status"): enums.AlertStatus,
    ("cases", "kind"): enums.CaseKind,
    ("cases", "status"): enums.CaseStatus,
    ("holds", "scope"): enums.HoldScope,
    ("holds", "basis"): enums.HoldBasis,
    ("holds", "state"): enums.HoldState,
    ("holds", "decision"): enums.HoldDecision,
    ("hold_events", "actor_type"): enums.ActorType,
    ("hold_explanations", "channel"): enums.ExplanationChannel,
    ("lea_instructions", "instruction"): enums.LeaInstructionType,
    ("notices", "language"): enums.Language,
    ("notices", "channel"): enums.NoticeChannel,
    ("notices", "delivery_status"): enums.NoticeDeliveryStatus,
    ("sop_breaches", "kind"): enums.SopBreachKind,
    ("complaints", "status"): enums.ComplaintStatus,
    ("traces", "strategy"): enums.TraceStrategy,
    ("traces", "status"): enums.TraceStatus,
    ("trace_recommendations", "status"): enums.RecommendationStatus,
    ("ai_drafts", "kind"): enums.DraftKind,
    ("ai_drafts", "language"): enums.Language,
    ("ai_drafts", "status"): enums.DraftStatus,
    ("str_reports", "status"): enums.StrReportStatus,
    ("ncrp_reports", "status"): enums.NcrpReportStatus,
    ("jobs", "status"): enums.JobStatus,
    ("idempotency_keys", "status"): enums.IdempotencyStatus,
    ("audit_log", "actor_type"): enums.ActorType,
    ("evidence_files", "quarantine_status"): EvidenceQuarantineStatus,
}


MIN_MIGRATION_COUNT = 13
MIN_PARTITION_COUNT = 4

_SA_TYPE_MAP: tuple[tuple[type[Any], str], ...] = (
    (UUID, "uuid"),
    (SmallInteger, "smallint"),
    (BigInteger, "bigint"),
    (Integer, "integer"),
    (Boolean, "boolean"),
    (Text, "text"),
    (LargeBinary, "bytea"),
    (JSONB, "jsonb"),
    (DateTime, "timestamptz"),
    (Date, "date"),
    (Numeric, "numeric"),
)


def _sa_type_family(col_type: Any) -> str:
    if isinstance(col_type, ARRAY):
        return "cidr[]" if isinstance(col_type.item_type, CIDR) else "text[]"
    for sa_cls, name in _SA_TYPE_MAP:
        if isinstance(col_type, sa_cls):
            return name
    msg = f"Unhandled SQLAlchemy type: {col_type!r}"
    raise AssertionError(msg)


def _pg_type_family(data_type: str, udt_name: str) -> str:
    if data_type == "ARRAY":
        if udt_name == "_cidr":
            return "cidr[]"
        if udt_name == "_text":
            return "text[]"
        return f"array:{udt_name}"
    if data_type == "timestamp with time zone":
        return "timestamptz"
    return data_type


async def test_t_db_01_migrations_applied(db_as: Any) -> None:
    """T-DB-01: all 13 migrations are applied cleanly from zero."""
    async with db_as("postgres") as conn:
        result = await conn.execute(
            text("select count(*) from supabase_migrations.schema_migrations"),
        )
        assert result.scalar_one() >= MIN_MIGRATION_COUNT


async def test_t_db_02_schema_parity(db_as: Any) -> None:
    """T-DB-02: Postgres columns (excluding partitions) match adapters.db.tables."""
    async with db_as("postgres") as conn:
        result = await conn.execute(
            text(
                """
                select
                  c.table_name,
                  c.column_name,
                  c.is_nullable,
                  c.data_type,
                  c.udt_name
                from information_schema.columns c
                join pg_namespace n on n.nspname = c.table_schema
                join pg_class cl on cl.relnamespace = n.oid and cl.relname = c.table_name
                where c.table_schema = 'prahari'
                  and not cl.relispartition
                order by c.table_name, c.ordinal_position
                """
            )
        )
        db_cols: dict[str, dict[str, tuple[bool, str]]] = {}
        for table_name, col_name, is_nullable, data_type, udt_name in result.all():
            db_cols.setdefault(table_name, {})[col_name] = (
                is_nullable == "YES",
                _pg_type_family(data_type, udt_name),
            )

    expected_tables = {t.name: t for t in tables.metadata.tables.values()}
    assert set(db_cols.keys()) == set(expected_tables.keys())

    for table_name, tbl in expected_tables.items():
        actual_cols = db_cols[table_name]
        model_cols = {col.name: (bool(col.nullable), _sa_type_family(col.type)) for col in tbl.columns}
        assert actual_cols == model_cols, f"Schema mismatch on table {table_name}"


async def test_t_db_03_enum_parity(db_as: Any) -> None:
    """T-DB-03: CHECK (... IN (...)) constraints match Python StrEnums."""
    any_pattern = re.compile(
        r"CHECK\s+\(\(?(\w+)\s*=\s*ANY\s+\(\(?ARRAY\[(.+?)\](?:::text\[\])?\)\)?",
        re.IGNORECASE,
    )
    in_pattern = re.compile(r"CHECK\s+\(\(?(\w+)\s+IN\s+\((.+?)\)\)\)", re.IGNORECASE)

    async with db_as("postgres") as conn:
        result = await conn.execute(
            text(
                """
                select cl.relname, pg_get_constraintdef(con.oid)
                from pg_constraint con
                join pg_class cl on cl.oid = con.conrelid
                join pg_namespace n on n.oid = cl.relnamespace
                where n.nspname = 'prahari'
                  and con.contype = 'c'
                  and not cl.relispartition
                """
            )
        )
        found: dict[tuple[str, str], set[str]] = {}
        for table_name, expr in result.all():
            for pattern in (any_pattern, in_pattern):
                for match in pattern.finditer(expr):
                    col = match.group(1)
                    vals = set(re.findall(r"'([^']+)'", match.group(2)))
                    if (table_name, col) in ENUM_COLUMN_MAP:
                        found[(table_name, col)] = vals

    assert set(found.keys()) == set(ENUM_COLUMN_MAP.keys())
    for key, enum_cls in ENUM_COLUMN_MAP.items():
        assert found[key] == {member.value for member in enum_cls}, f"Enum mismatch on {key}"


async def test_t_db_04_rls_tenant_isolation_all_tables(db_as: Any) -> None:
    """T-DB-04: tenant B cannot select, update, or insert tenant A rows across all 34 tables."""
    append_only = {"payment_events", "hold_events", "case_events"}
    async with db_as("postgres") as conn:
        rows_a = await insert_tenant_fixture_bundle(conn, SEED_TENANT_PRBA, seed=101)

        await conn.execute(text("set local role prahari_api"))
        await conn.execute(
            text("select set_config('app.tenant_id', :tid, true)"),
            {"tid": str(SEED_TENANT_PRBB)},
        )
        await conn.execute(text("select set_config('app.scope', 'tenant', true)"))

        for tbl in TENANT_SCOPED_TABLES:
            sel = await conn.execute(select(tbl))
            assert sel.all() == [], f"Tenant B unexpectedly saw rows in {tbl.name}"

            if tbl.name not in append_only:
                upd = await conn.execute(update(tbl).values(tenant_id=SEED_TENANT_PRBB))
                assert upd.rowcount == 0, f"Tenant B unexpectedly updated rows in {tbl.name}"

            # Verify cross-tenant INSERT fails with SQLSTATE 42501
            sp = await conn.begin_nested()
            try:
                with pytest.raises(DBAPIError) as exc_info:
                    await conn.execute(insert(tbl).values(**rows_a[tbl.name]))
                assert getattr(exc_info.value.orig, "sqlstate", None) == "42501"
            finally:
                await sp.rollback()


async def test_t_db_05_rls_fails_closed_without_tenant(db_as: Any) -> None:
    """T-DB-05: with no app.tenant_id set, prahari_api sees 0 rows in all 34 tables + audit_log."""
    async with db_as("postgres") as conn:
        await insert_tenant_fixture_bundle(conn, SEED_TENANT_PRBA, seed=202)
        await conn.execute(text("set local role prahari_api"))
        await conn.execute(text("select set_config('app.tenant_id', '', true)"))
        await conn.execute(text("select set_config('app.scope', 'tenant', true)"))

        for tbl in [*TENANT_SCOPED_TABLES, tables.audit_log]:
            sel = await conn.execute(select(tbl))
            assert sel.all() == [], f"No-tenant scope leaked rows in {tbl.name}"


@pytest.mark.parametrize("role", ["prahari_api", "prahari_worker"])
async def test_t_db_06_append_only_tables_immutable(db_as: Any, role: str) -> None:
    """T-DB-06: API and worker roles cannot UPDATE or DELETE audit_log or *_events."""
    async with db_as("postgres") as conn:
        await insert_tenant_fixture_bundle(conn, SEED_TENANT_PRBA, seed=303)
        await conn.execute(text(f"set local role {role}"))
        await conn.execute(
            text("select set_config('app.tenant_id', :tid, true)"),
            {"tid": str(SEED_TENANT_PRBA)},
        )

        for tbl in (
            tables.audit_log,
            tables.payment_events,
            tables.hold_events,
            tables.case_events,
        ):
            sp_upd = await conn.begin_nested()
            try:
                with pytest.raises(DBAPIError):
                    await conn.execute(update(tbl))
            finally:
                await sp_upd.rollback()

            sp_del = await conn.begin_nested()
            try:
                with pytest.raises(DBAPIError):
                    await conn.execute(delete(tbl))
            finally:
                await sp_del.rollback()


async def test_t_db_07_partitions_and_missing_partition_failure(db_as: Any) -> None:
    """T-DB-07: ensure_monthly_partitions creates future partitions; distant future fails loudly."""
    async with db_as("postgres") as conn:
        await conn.execute(text("select prahari.ensure_monthly_partitions('transactions', 2)"))
        res = await conn.execute(
            text(
                """
                select count(*)
                from pg_inherits i
                join pg_class parent on parent.oid = i.inhparent
                join pg_namespace n on n.oid = parent.relnamespace
                where n.nspname = 'prahari' and parent.relname = 'transactions'
                """
            )
        )
        assert res.scalar_one() >= MIN_PARTITION_COUNT

        far_future = datetime(2030, 6, 15, 12, 0, tzinfo=UTC)
        with pytest.raises(DBAPIError):
            await conn.execute(
                insert(tables.transactions).values(
                    id=det_uuid(404, 99),
                    tenant_id=SEED_TENANT_PRBA,
                    occurred_at=far_future,
                    txn_ref="FUTURE-001",
                    rrn="123456789012",
                    rail="UPI",
                    direction="DEBIT",
                    account_id=det_uuid(404, 98),
                    amount_paise=1000,
                    status="COMPLETED",
                    created_at=BASE_TIME,
                )
            )


async def test_t_db_08_consortium_isolation_and_lookup(db_as: Any) -> None:
    """T-DB-08: consortium/feed tables unreadable in tenant scope; lookup returns only requested ids."""
    id1 = det_bytes(501, "net")
    id2 = det_bytes(502, "net")
    id_unrequested = det_bytes(503, "net")

    async with db_as("postgres") as conn:
        await conn.execute(
            insert(tables.consortium_identifiers).values(
                net_id=id1,
                key_id="c1",
                id_type="VPA",
                risk_level="SUSPECT",
                score=0.75,
                reporting_banks=2,
                first_reported_at=BASE_TIME,
                last_signal_at=BASE_TIME,
                cluster_id=None,
            )
        )
        await conn.execute(
            insert(tables.consortium_identifiers).values(
                net_id=id_unrequested,
                key_id="c1",
                id_type="VPA",
                risk_level="CONFIRMED_MULE",
                score=0.97,
                reporting_banks=3,
                first_reported_at=BASE_TIME,
                last_signal_at=BASE_TIME,
                cluster_id=None,
            )
        )
        await conn.execute(
            insert(tables.mobile_risk).values(
                net_id=id1,
                level="HIGH",
                source="DOT_FRI_SYNTH",
                listed_at=BASE_TIME,
                expires_at=None,
            )
        )
        await conn.execute(
            insert(tables.revoked_mobiles).values(
                net_id=id2,
                revoked_at=BASE_TIME,
            )
        )

        await conn.execute(text("set local role prahari_api"))
        await conn.execute(
            text("select set_config('app.tenant_id', :tid, true)"),
            {"tid": str(SEED_TENANT_PRBA)},
        )
        await conn.execute(text("select set_config('app.scope', 'tenant', true)"))

        for tbl in (
            tables.consortium_identifiers,
            tables.consortium_signals,
            tables.consortium_links,
            tables.consortium_clusters,
            tables.mobile_risk,
            tables.revoked_mobiles,
        ):
            res = await conn.execute(select(tbl))
            assert res.all() == [], f"Tenant scope read consortium table {tbl.name}"

        lookup_res = await conn.execute(
            text("select * from prahari.consortium_lookup(:ids)"),
            {"ids": [id1, id2]},
        )
        found = {row.net_id: row for row in lookup_res.all()}
        assert set(found.keys()) == {id1, id2}
        assert found[id1].risk_level == "SUSPECT"
        assert found[id1].mobile_risk_level == "HIGH"
        assert found[id2].revoked is True
        assert id_unrequested not in found

        too_many = [det_bytes(1000 + i, "many") for i in range(501)]
        overflow_res = await conn.execute(
            text("select * from prahari.consortium_lookup(:ids)"),
            {"ids": too_many},
        )
        assert overflow_res.all() == []


async def test_decision_immutability_trigger(db_as: Any) -> None:
    """Updating feature_snapshot fails; updating state succeeds."""
    async with db_as("postgres") as conn:
        rows = await insert_tenant_fixture_bundle(conn, SEED_TENANT_PRBA, seed=606)
        dec_id = rows["payment_decisions"]["id"]

        await conn.execute(text("set local role prahari_api"))
        await conn.execute(
            text("select set_config('app.tenant_id', :tid, true)"),
            {"tid": str(SEED_TENANT_PRBA)},
        )

        sp = await conn.begin_nested()
        try:
            with pytest.raises(DBAPIError):
                await conn.execute(
                    update(tables.payment_decisions)
                    .where(tables.payment_decisions.c.id == dec_id)
                    .values(feature_snapshot={"tampered": True})
                )
        finally:
            await sp.rollback()

        res = await conn.execute(
            update(tables.payment_decisions)
            .where(tables.payment_decisions.c.id == dec_id)
            .values(state="APPROVED", next_deadline_at=None, version=2)
        )
        assert res.rowcount == 1


async def test_models_app_config_and_consortium_signal_rls(db_as: Any) -> None:
    """SEC-002/008: Tenant scope cannot mutate models/app_config or forge another bank's signal."""
    async with db_as("prahari_api", SEED_TENANT_PRBA, "tenant") as conn:
        sp = await conn.begin_nested()
        try:
            with pytest.raises(DBAPIError):
                await conn.execute(
                    insert(tables.models).values(
                        id=det_uuid(701, 1),
                        name="evil_model",
                        version="1.0",
                        kind="PAYER_APP",
                        format="BUILTIN",
                        feature_schema_version="fs-1",
                        metrics={},
                        status="CHAMPION",
                        created_at=BASE_TIME,
                    )
                )
        finally:
            await sp.rollback()

        sp2 = await conn.begin_nested()
        try:
            with pytest.raises(DBAPIError):
                await conn.execute(
                    insert(tables.app_config).values(
                        key="evil",
                        value={"x": 1},
                        updated_at=BASE_TIME,
                    )
                )
        finally:
            await sp2.rollback()

    async with db_as("prahari_api", SEED_TENANT_PRBA, "consortium") as conn:
        sp3 = await conn.begin_nested()
        try:
            with pytest.raises(DBAPIError):
                await conn.execute(
                    insert(tables.consortium_signals).values(
                        id=det_uuid(702, 1),
                        reporting_tenant_id=SEED_TENANT_PRBB,
                        net_id=det_bytes(702, "n"),
                        id_type="VPA",
                        signal="MULE_CONFIRMED",
                        created_at=BASE_TIME,
                    )
                )
        finally:
            await sp3.rollback()


async def test_cross_tenant_links_are_rejected_by_composite_foreign_keys(db_as: Any) -> None:
    """A tenant-B row may not reference tenant A's customer, even as a superuser bypassing RLS."""
    async with db_as("postgres") as conn:
        rows_a = await insert_tenant_fixture_bundle(conn, SEED_TENANT_PRBA, seed=707)
        rows_b = await insert_tenant_fixture_bundle(conn, SEED_TENANT_PRBB, seed=708)
        foreign_customer = rows_a["customers"]["id"]
        sp = await conn.begin_nested()
        try:
            with pytest.raises(DBAPIError, match="same_tenant_fk"):
                await conn.execute(
                    update(tables.accounts)
                    .where(tables.accounts.c.id == rows_b["accounts"]["id"])
                    .values(customer_id=foreign_customer)
                )
        finally:
            await sp.rollback()
        # Same-tenant links still work.
        res = await conn.execute(
            update(tables.accounts)
            .where(tables.accounts.c.id == rows_b["accounts"]["id"])
            .values(customer_id=rows_b["customers"]["id"])
        )
        assert res.rowcount == 1
