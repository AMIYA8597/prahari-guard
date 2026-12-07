"""Integration tests for B3 Postgres auth RPCs, nonce store, and idempotency store."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import insert, text

from prahari.adapters.db import tables
from prahari.adapters.db.engine import create_db_engine
from prahari.adapters.db.repositories.auth_repo import (
    PostgresAuthRepository,
    PostgresNonceStore,
    PostgresTokenRevocationStore,
)
from prahari.adapters.db.repositories.idempotency_repo import PostgresIdempotencyStore
from prahari.domain.enums import ApiClientStatus, Role
from prahari.ports.auth import IdempotencyAcquireCmd
from tests.conftest import make_test_settings
from tests.factories.db_rows import SEED_TENANT_PRBA, det_bytes, det_uuid

pytestmark = pytest.mark.integration


async def test_security_definer_auth_rpcs_and_stores(db_as: Any) -> None:
    """Verify memberships_for_user, api_client_by_prefix, PostgresNonceStore, and PostgresIdempotencyStore."""
    uid = det_uuid(910, 1)
    cid = det_uuid(910, 2)
    now = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
    prefix = "prk_test_91000001"

    async with db_as("postgres") as conn:
        await conn.execute(
            insert(tables.memberships).values(
                tenant_id=SEED_TENANT_PRBA,
                user_id=uid,
                role=Role.ANALYST.value,
                display_name="Integration Analyst",
                active=True,
                created_at=now,
            )
        )
        await conn.execute(
            insert(tables.api_clients).values(
                id=cid,
                tenant_id=SEED_TENANT_PRBA,
                name="int-client",
                key_prefix=prefix,
                key_hash=det_bytes(910, "kh"),
                signing_secret_enc=det_bytes(910, "sec"),
                scopes=["payments:score"],
                allowed_ips=None,
                status=ApiClientStatus.ACTIVE.value,
                last_used_at=None,
                created_by=uid,
                created_at=now,
                revoked_at=None,
            )
        )

        await conn.execute(text("set local role prahari_api"))
        res_m = await conn.execute(
            text("select * from prahari.memberships_for_user(:uid)"),
            {"uid": uid},
        )
        rows_m = res_m.all()
        assert len(rows_m) == 1
        assert rows_m[0].tenant_code == "PRBA"

        res_empty = await conn.execute(
            text("select * from prahari.memberships_for_user(:uid)"),
            {"uid": UUID("01930000-0000-7000-8000-999999999999")},
        )
        assert res_empty.all() == []

        res_c = await conn.execute(
            text("select * from prahari.api_client_by_prefix(:p)"),
            {"p": prefix},
        )
        assert res_c.one().id == cid

    # Verify engine-based repository / nonce / idempotency stores cleanly against live DB
    engine = create_db_engine(make_test_settings())
    try:
        repo = PostgresAuthRepository(engine)
        assert await repo.api_client_by_prefix("prk_test_unknown1") is None
        nonce_store = PostgresNonceStore(engine)
        nonce_val = f"int-nonce-{uuid4()}"
        assert await nonce_store.check_and_record(cid, nonce_val, now, 600) is True
        assert await nonce_store.check_and_record(cid, nonce_val, now, 600) is False

        idem = PostgresIdempotencyStore(engine)
        res_acq = await idem.acquire(
            IdempotencyAcquireCmd(
                tenant_id=SEED_TENANT_PRBA,
                principal_id="user:int",
                key=f"int-idem-{uuid4()}",
                method="POST",
                path="/v1/admin/memberships",
                request_hash=det_bytes(910, "ih"),
                now=now,
                expires_at=now + timedelta(hours=24),
            )
        )
        assert res_acq.outcome == "ACQUIRED"

        rev_store = PostgresTokenRevocationStore(engine)
        tok_id = f"jti:{uuid4()}"
        assert await rev_store.is_token_revoked(tok_id, now.timestamp()) is False
        await rev_store.revoke_token(tok_id, (now + timedelta(minutes=10)).timestamp())
        assert await rev_store.is_token_revoked(tok_id, now.timestamp()) is True
        assert await rev_store.is_token_revoked(tok_id, (now + timedelta(minutes=20)).timestamp()) is False

        await rev_store.revoke_user_sessions(uid, now.timestamp())
        rev_before = await rev_store.user_revoked_before(uid)
        assert rev_before is not None
        assert rev_before == pytest.approx(now.timestamp(), abs=1.0)
    finally:
        await engine.dispose()
