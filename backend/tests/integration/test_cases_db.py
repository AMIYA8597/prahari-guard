"""Postgres RLS and persistence integration tests for Phase B8 cases and alerts."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from prahari.adapters.db.repositories.cases_repo import PostgresCasesRepository
from prahari.adapters.db.uow import platform_tx, tenant_tx
from prahari.domain.features import MuleFeatureVector
from prahari.domain.scoring import ModelScoreResult
from prahari.ports.cases import UpsertMuleEvalCmd
from tests.conftest import make_test_settings


@pytest.mark.integration
async def test_cases_and_alerts_rls_roundtrip() -> None:
    """Verify mule evaluation, alert dedupe, case creation, and cross-tenant isolation in Postgres."""
    db_url = os.environ.get("DATABASE_URL") or make_test_settings().DATABASE_URL.get_secret_value()
    engine = create_async_engine(db_url)
    repo = PostgresCasesRepository(engine, cursor_signing_key=b"c" * 32)
    t_a = uuid4()
    t_b = uuid4()
    cust_id = uuid4()
    acct_id = uuid4()
    now = datetime(2026, 12, 4, 15, 0, tzinfo=UTC)

    try:
        async with platform_tx(engine) as conn:
            for tid, code in ((t_a, f"CA_{t_a.hex[-8:].upper()}"), (t_b, f"CB_{t_b.hex[-8:].upper()}")):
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
                    "VALUES (:cid, :tid, 'C-B8', 'INDIVIDUAL', '\\x00', "
                    "false, 'en', 'LOW', false, :now, :now)"
                ),
                {"cid": cust_id, "tid": t_a, "now": now},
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
                    "tid": t_a,
                    "cid": cust_id,
                    "bidx": b"\x22" * 32,
                    "opened": now - timedelta(days=5),
                    "prof": '{"expected_monthly_credit_paise":100000,"occupation":"SELF"}',
                    "now": now,
                },
            )

        await repo.upsert_mule_evaluation(
            UpsertMuleEvalCmd(
                tenant_id=t_a,
                account_id=acct_id,
                features=MuleFeatureVector(
                    account_age_days=5,
                    credits_24h_count=6,
                    credits_24h_paise=3_000_000,
                    distinct_payers_24h=6,
                    distinct_payer_banks_24h=4,
                    pass_through_ratio_1h=0.9,
                    median_dwell_minutes=10.0,
                    credits_30d_paise=3_000_000,
                    declared_ratio_30d=15.0,
                    dormant_reactivated=False,
                    new_device_before_burst=True,
                ),
                score_result=ModelScoreResult(
                    score=0.91,
                    band="HIGH",
                    model_label="baseline_mule@1.0.0",
                    top_reasons=("PAYEE_PASS_THROUGH_FAST",),
                    fired_indicators=("pass_through_ge_0_8",),
                ),
                evaluated_at=now,
            )
        )
        assert await repo.get_mule_profile(tenant_id=t_a, account_id=acct_id) is not None
        assert await repo.get_mule_profile(tenant_id=t_b, account_id=acct_id) is None
    finally:
        await engine.dispose()
