"""Unit tests verifying domain enums, SQLAlchemy Core metadata, and SQL migration parity."""

from __future__ import annotations

import re
from pathlib import Path

from prahari.adapters.db import tables
from prahari.domain import enums

REPO_ROOT = Path(__file__).resolve().parents[3]
MIGRATIONS_DIR = REPO_ROOT / "supabase" / "migrations"


def test_metadata_schema_and_table_count() -> None:
    assert tables.metadata.schema == "prahari"
    expected_tables = {
        "prahari.tenants",
        "prahari.memberships",
        "prahari.api_clients",
        "prahari.request_nonces",
        "prahari.tenant_counters",
        "prahari.app_config",
        "prahari.customers",
        "prahari.trusted_contacts",
        "prahari.accounts",
        "prahari.account_vpas",
        "prahari.liquidity_events",
        "prahari.payee_edges",
        "prahari.transactions",
        "prahari.transaction_refs",
        "prahari.payment_decisions",
        "prahari.payment_decision_refs",
        "prahari.payment_events",
        "prahari.policies",
        "prahari.models",
        "prahari.shadow_scores",
        "prahari.mobile_risk",
        "prahari.revoked_mobiles",
        "prahari.consortium_identifiers",
        "prahari.consortium_signals",
        "prahari.consortium_links",
        "prahari.consortium_clusters",
        "prahari.mule_features",
        "prahari.mule_scores",
        "prahari.alerts",
        "prahari.cases",
        "prahari.case_notes",
        "prahari.case_events",
        "prahari.holds",
        "prahari.hold_events",
        "prahari.hold_explanations",
        "prahari.lea_instructions",
        "prahari.notices",
        "prahari.sop_breaches",
        "prahari.complaints",
        "prahari.traces",
        "prahari.trace_recommendations",
        "prahari.ai_drafts",
        "prahari.str_reports",
        "prahari.ncrp_reports",
        "prahari.jobs",
        "prahari.outbox",
        "prahari.idempotency_keys",
        "prahari.audit_log",
        "prahari.evidence_files",
        "prahari.revoked_tokens",
        "prahari.revoked_user_sessions",
    }
    assert set(tables.metadata.tables.keys()) == expected_tables


def test_sql_migrations_present_and_match_tables_and_triggers() -> None:
    migration_files = sorted(MIGRATIONS_DIR.glob("*.sql"))
    min_migration_count = 13
    assert len(migration_files) >= min_migration_count

    sql_text = "\n".join(p.read_text(encoding="utf-8") for p in migration_files)
    created_tables = set(re.findall(r"create table prahari\.([a-z_]+)\s*\(", sql_text))
    model_tables = {tbl.name for tbl in tables.metadata.tables.values()}
    assert created_tables == model_tables

    for append_only_tbl in ("audit_log", "payment_events", "hold_events", "case_events"):
        assert f"before update or delete on prahari.{append_only_tbl}" in sql_text


def test_enums_have_string_values() -> None:
    assert enums.TenantKind.BANK == "BANK"
    assert enums.Role.COMPLIANCE_OFFICER == "COMPLIANCE_OFFICER"
    assert enums.HoldState.ACTIVE_AWAITING_EXPLANATION == "ACTIVE_AWAITING_EXPLANATION"
    assert enums.TraceStrategy.HAIRCUT == "HAIRCUT"
    assert enums.PaymentState.AWAITING_TRUSTED_CONFIRMATION == "AWAITING_TRUSTED_CONFIRMATION"
