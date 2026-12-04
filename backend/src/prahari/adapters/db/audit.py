"""Postgres transactional helper for hash-chained audit_log inserts (S9.13)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import insert, select, text
from sqlalchemy.ext.asyncio import AsyncConnection

from prahari.adapters.db import tables
from prahari.domain.audit import GENESIS_PREV_HASH, AuditBody, compute_audit_hash
from prahari.domain.enums import ActorType


@dataclass(frozen=True, slots=True)
class AuditWriteInput:
    """Parameters for appending an immutable audit entry inside an open transaction."""

    tenant_id: UUID | None
    occurred_at: datetime
    actor_type: ActorType
    actor_id: str
    action: str
    entity_type: str
    entity_id: str
    request_id: str | None
    payload: dict[str, Any]


async def append_audit_entry(conn: AsyncConnection, entry: AuditWriteInput) -> tuple[int, bytes]:
    """Serialize per-tenant chain via advisory transaction lock and append next audit_log row."""
    lock_key = f"audit:{entry.tenant_id}" if entry.tenant_id is not None else "audit:platform"
    await conn.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:lock_key))"),
        {"lock_key": lock_key},
    )

    if entry.tenant_id is None:
        prev_stmt = (
            select(tables.audit_log.c.seq, tables.audit_log.c.hash)
            .where(tables.audit_log.c.tenant_id.is_(None))
            .order_by(tables.audit_log.c.seq.desc())
            .limit(1)
        )
    else:
        prev_stmt = (
            select(tables.audit_log.c.seq, tables.audit_log.c.hash)
            .where(tables.audit_log.c.tenant_id == entry.tenant_id)
            .order_by(tables.audit_log.c.seq.desc())
            .limit(1)
        )

    prev = (await conn.execute(prev_stmt)).first()
    seq = int(prev.seq) + 1 if prev is not None else 1
    prev_hash = bytes(prev.hash) if prev is not None else GENESIS_PREV_HASH

    body = AuditBody(
        tenant_id=entry.tenant_id,
        seq=seq,
        occurred_at=entry.occurred_at,
        actor_type=entry.actor_type.value,
        actor_id=entry.actor_id,
        action=entry.action,
        entity_type=entry.entity_type,
        entity_id=entry.entity_id,
        request_id=entry.request_id,
        payload=entry.payload,
    )
    entry_hash = compute_audit_hash(prev_hash, body)

    await conn.execute(
        insert(tables.audit_log).values(
            tenant_id=entry.tenant_id,
            seq=seq,
            occurred_at=entry.occurred_at,
            actor_type=entry.actor_type.value,
            actor_id=entry.actor_id,
            action=entry.action,
            entity_type=entry.entity_type,
            entity_id=entry.entity_id,
            request_id=entry.request_id,
            payload=entry.payload,
            prev_hash=prev_hash,
            hash=entry_hash,
        )
    )
    return seq, entry_hash
