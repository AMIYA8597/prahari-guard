"""Live Postgres 18 integration test for zero-downtime PII encryption key rotation."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import and_, insert, select
from sqlalchemy.ext.asyncio import create_async_engine

from prahari.adapters.db import tables
from prahari.adapters.db.key_rotation import rotate_pii_keys
from prahari.adapters.db.uow import platform_tx, tenant_tx
from prahari.core.clock import FrozenClock
from prahari.core.crypto import AesGcmKeyring

DEFAULT_DB_URL = "postgresql+asyncpg://postgres:postgres@127.0.0.1:54322/postgres"  # pragma: allowlist secret


@pytest.mark.integration
async def test_live_postgres_pii_key_rotation_idempotent_and_audited() -> None:
    """Encrypt rows under k1, dry-run inspect, rotate to k2, verify audit & k2-only decryption."""
    db_url = os.environ.get("TEST_DATABASE_URL") or DEFAULT_DB_URL
    engine = create_async_engine(db_url)
    now = datetime(2026, 12, 6, 10, 0, tzinfo=UTC)
    clock = FrozenClock(now)

    k1 = b"\x31" * 32
    k2 = b"\x32" * 32
    ring_v1 = AesGcmKeyring({"k1": k1}, active_kid="k1")
    ring_v2 = AesGcmKeyring({"k1": k1, "k2": k2}, active_kid="k2")
    ring_k2_only = AesGcmKeyring({"k2": k2}, active_kid="k2")

    tid = uuid4()
    cust_id = uuid4()
    acct_id = uuid4()
    client_id = uuid4()
    aad = str(tid).encode("utf-8")

    try:
        async with platform_tx(engine) as conn:
            await conn.execute(
                insert(tables.tenants).values(
                    id=tid,
                    code=f"ROT_{tid.hex[:8].upper()}",
                    name="KeyRotationBank",
                    kind="BANK",
                    bank_code=None,
                    created_at=now,
                )
            )
        async with tenant_tx(engine, tid) as conn:
            await conn.execute(
                insert(tables.customers).values(
                    id=cust_id,
                    tenant_id=tid,
                    external_ref="CUST-ROT-1",
                    customer_type="INDIVIDUAL",
                    full_name_enc=ring_v1.encrypt("Meera Deshmukh", aad=aad),
                    mobile_enc=ring_v1.encrypt("+919876500002", aad=aad),
                    mobile_bidx=b"\x0a" * 32,
                    email_enc=ring_v1.encrypt("meera@example.test", aad=aad),
                    is_person_with_disability=False,
                    preferred_language="en",
                    kyc_risk_category="LOW",
                    kill_switch_on=False,
                    created_at=now,
                    updated_at=now,
                )
            )
            await conn.execute(
                insert(tables.accounts).values(
                    id=acct_id,
                    tenant_id=tid,
                    customer_id=cust_id,
                    account_number_enc=ring_v1.encrypt("000112233445", aad=aad),
                    account_bidx=b"\x0b" * 32,
                    ifsc="PRBA0000001",
                    account_type="INDIVIDUAL",
                    status="ACTIVE",
                    opened_at=now - timedelta(days=60),
                    declared_profile={"expected_monthly_credit_paise": 100000, "occupation": "SELF"},
                    balance_paise=500_000,
                    created_at=now,
                    updated_at=now,
                )
            )
            await conn.execute(
                insert(tables.api_clients).values(
                    id=client_id,
                    tenant_id=tid,
                    name="rot-client",
                    key_prefix=f"prk_test_{tid.hex[:8]}",
                    key_hash=b"\x0c" * 32,
                    signing_secret_enc=ring_v1.encrypt(b"s" * 32, aad=None),
                    scopes=["payments:score"],
                    status="ACTIVE",
                    created_at=now,
                    created_by=uuid4(),
                )
            )

        dry = await rotate_pii_keys(engine, keyring=ring_v2, clock=clock, tenant_id=tid, dry_run=True)
        assert dry.fields_rewrapped == 5  # full_name, mobile, email, account_number, signing_secret

        applied = await rotate_pii_keys(engine, keyring=ring_v2, clock=clock, tenant_id=tid, dry_run=False)
        assert applied.fields_rewrapped == 5
        assert applied.by_table == {"customers": 3, "accounts": 1, "api_clients": 1}

        async with tenant_tx(engine, tid) as conn:
            cust_row = (
                await conn.execute(
                    select(
                        tables.customers.c.full_name_enc,
                        tables.customers.c.mobile_enc,
                        tables.customers.c.email_enc,
                    ).where(and_(tables.customers.c.tenant_id == tid, tables.customers.c.id == cust_id))
                )
            ).one()
            assert ring_k2_only.inspect_kid(cust_row.full_name_enc) == "k2"
            assert ring_k2_only.decrypt_text(cust_row.full_name_enc, aad=aad) == "Meera Deshmukh"
            assert ring_k2_only.decrypt_text(cust_row.mobile_enc, aad=aad) == "+919876500002"
            assert ring_k2_only.decrypt_text(cust_row.email_enc, aad=aad) == "meera@example.test"

            acct_row = (
                await conn.execute(
                    select(tables.accounts.c.account_number_enc).where(
                        and_(tables.accounts.c.tenant_id == tid, tables.accounts.c.id == acct_id)
                    )
                )
            ).one()
            assert ring_k2_only.decrypt_text(acct_row.account_number_enc, aad=aad) == "000112233445"

            cli_row = (
                await conn.execute(
                    select(tables.api_clients.c.signing_secret_enc).where(
                        and_(tables.api_clients.c.tenant_id == tid, tables.api_clients.c.id == client_id)
                    )
                )
            ).one()
            assert ring_k2_only.decrypt(cli_row.signing_secret_enc, aad=None) == b"s" * 32

            audit_row = (
                await conn.execute(
                    select(tables.audit_log.c.action, tables.audit_log.c.payload).where(
                        and_(
                            tables.audit_log.c.tenant_id == tid,
                            tables.audit_log.c.action == "crypto.pii_key_rotated",
                        )
                    )
                )
            ).first()
            assert audit_row is not None
            assert audit_row.payload["target_kid"] == "k2"

        # Idempotent second run re-wraps 0 fields
        second = await rotate_pii_keys(
            engine, keyring=ring_k2_only, clock=clock, tenant_id=tid, dry_run=False
        )
        assert second.fields_rewrapped == 0
    finally:
        await engine.dispose()
