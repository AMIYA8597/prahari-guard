"""R20 on real Postgres: policy and model lifecycle changes write audit_log rows (P4 item 30)."""

from __future__ import annotations

import asyncio
import os
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from prahari.adapters.db.repositories.payments_repo import PostgresPaymentsRepository
from prahari.adapters.db.uow import platform_tx, tenant_tx
from prahari.core.errors import ConflictError
from prahari.core.ids import new_id
from prahari.domain.enums import ActorType, PolicyStatus
from prahari.ports.payments import ActorContext, ModelRecord, PolicyRecord

NOW = datetime(2026, 12, 12, 8, 0, tzinfo=UTC)


@pytest.mark.integration
async def test_policy_and_model_lifecycle_is_audited_atomically() -> None:
    api_url = os.environ.get("DATABASE_URL")
    if not api_url:
        pytest.skip("DATABASE_URL (prahari_api) required")
    engine = create_async_engine(api_url)
    repo = PostgresPaymentsRepository(engine, cursor_signing_key=b"c" * 32)
    tid = uuid4()
    actor = ActorContext(tenant_id=tid, actor_type=ActorType.USER, actor_id="audit-user", request_id="req-1")
    content = {
        "policy_version": "2026.12.77",
        "rules": [],
        "degraded": {"allow_below_paise": 1, "else_action": "ALLOW"},
    }
    try:
        async with platform_tx(engine) as conn:
            await conn.execute(
                text(
                    "INSERT INTO prahari.tenants(id, code, name, kind, created_at) "
                    "VALUES (:i, :c, :c, 'BANK', :n)"
                ),
                {"i": tid, "c": f"AU_{tid.hex[-8:].upper()}", "n": NOW},
            )
        draft = PolicyRecord(
            tenant_id=tid,
            version="2026.12.77",
            content=content,
            content_hash="h1",
            status=PolicyStatus.DRAFT,
            simulation=None,
            created_by=uuid4(),
            approved_by=None,
            created_at=NOW,
            activated_at=None,
        )
        await repo.upsert_policy(draft, actor=actor, at=NOW)
        later = NOW + timedelta(minutes=5)
        await repo.update_policy(
            replace(draft, status=PolicyStatus.SHADOW),
            actor=actor,
            action="policy.shadowed",
            at=later,
        )

        model = ModelRecord(
            id=new_id(),
            name=f"audit_model_{tid.hex[:6]}",
            version="1.0.0",
            kind="PAYER_APP",
            format="BUILTIN",
            artifact_uri=None,
            artifact_sha256=None,
            feature_schema_version="fs-1",
            metrics={},
            status="REGISTERED",
            created_at=NOW,
            promoted_at=None,
        )
        await repo.create_model(model, actor=actor)

        async with tenant_tx(engine, tid) as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT action, entity_type, entity_id, actor_id, request_id, occurred_at "
                        "FROM prahari.audit_log WHERE tenant_id = :t ORDER BY seq"
                    ),
                    {"t": tid},
                )
            ).all()
        assert [(r.action, r.entity_type, r.entity_id, r.actor_id, r.request_id) for r in rows] == [
            ("policy.draft_saved", "POLICY", "2026.12.77", "audit-user", "req-1"),
            ("policy.shadowed", "POLICY", "2026.12.77", "audit-user", "req-1"),
        ]
        assert rows[1].occurred_at == later

        async with platform_tx(engine) as conn:
            mrows = (
                await conn.execute(
                    text(
                        "SELECT action, actor_id FROM prahari.audit_log "
                        "WHERE tenant_id IS NULL AND entity_type = 'MODEL' AND entity_id = :m"
                    ),
                    {"m": str(model.id)},
                )
            ).all()
        assert [(r.action, r.actor_id) for r in mrows] == [("model.registered", "audit-user")]
    finally:
        await engine.dispose()


@pytest.mark.integration
async def test_concurrent_policy_approvals_from_the_same_read_only_one_wins() -> None:
    api_url = os.environ.get("DATABASE_URL")
    if not api_url:
        pytest.skip("DATABASE_URL (prahari_api) required")
    engine = create_async_engine(api_url)
    repo = PostgresPaymentsRepository(engine, cursor_signing_key=b"c" * 32)
    tid = uuid4()
    actor = ActorContext(tenant_id=tid, actor_type=ActorType.USER, actor_id="cas-user", request_id="req-2")
    try:
        async with platform_tx(engine) as conn:
            await conn.execute(
                text(
                    "INSERT INTO prahari.tenants(id, code, name, kind, created_at) "
                    "VALUES (:i, :c, :c, 'BANK', :n)"
                ),
                {"i": tid, "c": f"CS_{tid.hex[-8:].upper()}", "n": NOW},
            )
        pending = PolicyRecord(
            tenant_id=tid,
            version="2026.12.78",
            content={"policy_version": "2026.12.78", "rules": []},
            content_hash="h2",
            status=PolicyStatus.DRAFT,
            simulation=None,
            created_by=uuid4(),
            approved_by=None,
            created_at=NOW,
            activated_at=None,
        )
        await repo.upsert_policy(pending, actor=actor, at=NOW)
        pending = await repo.update_policy(
            replace(pending, status=PolicyStatus.PENDING_APPROVAL, simulation={"changed_count": 0}),
            actor=actor,
            action="policy.simulated",
            at=NOW,
            expected=pending,
        )
        results = await asyncio.gather(
            *(
                repo.update_policy(
                    replace(pending, approved_by=uuid4()),
                    actor=actor,
                    action="policy.approved",
                    at=NOW,
                    expected=pending,
                )
                for _ in range(2)
            ),
            return_exceptions=True,
        )
        assert sum(isinstance(r, PolicyRecord) for r in results) == 1
        assert sum(isinstance(r, ConflictError) for r in results) == 1
        async with tenant_tx(engine, tid) as conn:
            approvals = (
                await conn.execute(
                    text(
                        "SELECT count(*) FROM prahari.audit_log "
                        "WHERE tenant_id = :t AND action = 'policy.approved'"
                    ),
                    {"t": tid},
                )
            ).scalar_one()
        assert approvals == 1
    finally:
        await engine.dispose()
