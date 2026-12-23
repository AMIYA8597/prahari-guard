"""Idempotent zero-downtime PII encryption key rotation across tenant tables."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from sqlalchemy import Table, and_, select, update
from sqlalchemy.ext.asyncio import AsyncEngine

from prahari.adapters.db import tables
from prahari.adapters.db.audit import AuditWriteInput, append_audit_entry
from prahari.adapters.db.uow import platform_tx, tenant_tx
from prahari.core.clock import Clock
from prahari.core.crypto import AesGcmKeyring
from prahari.domain.enums import ActorType


@dataclass(slots=True)
class KeyRotationReport:
    """Summary of inspected and re-wrapped ciphertext columns during key rotation."""

    target_kid: str
    dry_run: bool
    tenants_processed: int = 0
    rows_scanned: int = 0
    fields_rewrapped: int = 0
    by_table: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class _EncryptedTableSpec:
    table: Table
    pk_col: str
    enc_cols: tuple[str, ...]
    use_tenant_aad: bool = True


_ROTATABLE_TABLES: tuple[_EncryptedTableSpec, ...] = (
    _EncryptedTableSpec(
        tables.customers,
        "id",
        ("full_name_enc", "mobile_enc", "email_enc"),
        use_tenant_aad=True,
    ),
    _EncryptedTableSpec(
        tables.trusted_contacts,
        "id",
        ("contact_name_enc", "contact_mobile_enc"),
        use_tenant_aad=True,
    ),
    _EncryptedTableSpec(
        tables.accounts,
        "id",
        ("account_number_enc",),
        use_tenant_aad=True,
    ),
    _EncryptedTableSpec(
        tables.hold_explanations,
        "id",
        ("text_enc",),
        use_tenant_aad=True,
    ),
    _EncryptedTableSpec(
        tables.notices,
        "id",
        ("rendered_body_enc",),
        use_tenant_aad=True,
    ),
    _EncryptedTableSpec(
        tables.complaints,
        "id",
        ("narrative_enc",),
        use_tenant_aad=True,
    ),
    _EncryptedTableSpec(
        tables.case_notes,
        "id",
        ("body_enc",),
        use_tenant_aad=True,
    ),
    _EncryptedTableSpec(
        tables.api_clients,
        "id",
        ("signing_secret_enc",),
        use_tenant_aad=False,
    ),
)


async def _rotate_table_for_tenant(
    conn: Any,
    spec: _EncryptedTableSpec,
    tenant_id: UUID,
    keyring: AesGcmKeyring,
    *,
    dry_run: bool,
) -> tuple[int, int]:
    cols = [spec.table.c[spec.pk_col], *(spec.table.c[col] for col in spec.enc_cols)]
    rows = (await conn.execute(select(*cols).where(spec.table.c.tenant_id == tenant_id))).fetchall()
    aad = str(tenant_id).encode("utf-8") if spec.use_tenant_aad else None
    rewrapped_count = 0
    for row in rows:
        updates: dict[str, bytes] = {}
        for col_name in spec.enc_cols:
            blob = getattr(row, col_name)
            if blob is not None and keyring.needs_rotation(blob):
                updates[col_name] = keyring.rewrap(blob, aad=aad)
                rewrapped_count += 1
        if updates and not dry_run:
            await conn.execute(
                update(spec.table)
                .where(
                    and_(
                        spec.table.c.tenant_id == tenant_id,
                        spec.table.c[spec.pk_col] == getattr(row, spec.pk_col),
                    )
                )
                .values(**updates)
            )
    return len(rows), rewrapped_count


async def rotate_pii_keys(
    engine: AsyncEngine,
    *,
    keyring: AesGcmKeyring,
    clock: Clock,
    tenant_id: UUID | None = None,
    dry_run: bool = False,
) -> KeyRotationReport:
    """Re-encrypt historical AES-256-GCM blobs across all tenants into `keyring.active_kid`."""
    report = KeyRotationReport(target_kid=keyring.active_kid, dry_run=dry_run)
    async with platform_tx(engine) as pconn:
        stmt = select(tables.tenants.c.id)
        if tenant_id is not None:
            stmt = stmt.where(tables.tenants.c.id == tenant_id)
        tenant_rows = (await pconn.execute(stmt)).fetchall()
        target_tenants = [row.id for row in tenant_rows]

    for tid in target_tenants:
        tenant_rewraps = 0
        table_counts: dict[str, int] = {}
        async with tenant_tx(engine, tid) as conn:
            for spec in _ROTATABLE_TABLES:
                scanned, rewrapped = await _rotate_table_for_tenant(
                    conn,
                    spec,
                    tid,
                    keyring,
                    dry_run=dry_run,
                )
                report.rows_scanned += scanned
                report.fields_rewrapped += rewrapped
                tenant_rewraps += rewrapped
                if rewrapped:
                    report.by_table[spec.table.name] = report.by_table.get(spec.table.name, 0) + rewrapped
                    table_counts[spec.table.name] = rewrapped
            if tenant_rewraps > 0 and not dry_run:
                await append_audit_entry(
                    conn,
                    AuditWriteInput(
                        tenant_id=tid,
                        occurred_at=clock.now(),
                        actor_type=ActorType.SYSTEM,
                        actor_id="cli:rotate-keys",
                        action="crypto.pii_key_rotated",
                        entity_type="tenant",
                        entity_id=str(tid),
                        request_id=None,
                        payload={
                            "target_kid": keyring.active_kid,
                            "fields_rewrapped": tenant_rewraps,
                            "tables": table_counts,
                        },
                    ),
                )
        report.tenants_processed += 1
    return report


_NOTE_BACKFILL_BATCH = 500


@dataclass(slots=True)
class CaseNoteBackfillReport:
    """Result of moving legacy plaintext case notes into encrypted ``body_enc`` (R13)."""

    dry_run: bool
    tenants_processed: int = 0
    notes_encrypted: int = 0
    by_tenant: dict[str, int] = field(default_factory=dict)


async def encrypt_legacy_case_notes(
    engine: AsyncEngine,
    *,
    keyring: AesGcmKeyring,
    clock: Clock,
    tenant_id: UUID | None = None,
    dry_run: bool = False,
) -> CaseNoteBackfillReport:
    """Encrypt every case note still stored as plaintext and clear the plaintext column.

    Idempotent: only rows with ``body_enc IS NULL`` are touched, so re-running after a crash
    or on an already-migrated database is a no-op. Each row is verified by decrypting the
    new ciphertext before the plaintext is cleared. Per tenant, one audit entry records the
    count (never the note text).
    """
    report = CaseNoteBackfillReport(dry_run=dry_run)
    async with platform_tx(engine) as pconn:
        stmt = select(tables.tenants.c.id)
        if tenant_id is not None:
            stmt = stmt.where(tables.tenants.c.id == tenant_id)
        target_tenants = [row.id for row in (await pconn.execute(stmt)).fetchall()]

    notes = tables.case_notes
    for tid in target_tenants:
        aad = str(tid).encode("utf-8")
        encrypted = 0
        async with tenant_tx(engine, tid) as conn:
            while True:
                rows = (
                    await conn.execute(
                        select(notes.c.id, notes.c.body)
                        .where(notes.c.tenant_id == tid, notes.c.body_enc.is_(None))
                        .order_by(notes.c.id)
                        .limit(_NOTE_BACKFILL_BATCH)
                    )
                ).fetchall()
                if not rows:
                    break
                if dry_run:
                    encrypted += len(rows)
                    break
                for row in rows:
                    blob = keyring.encrypt(str(row.body), aad=aad)
                    if keyring.decrypt_text(blob, aad=aad) != str(row.body):
                        msg = f"Round-trip check failed for case note {row.id}"
                        raise RuntimeError(msg)
                    await conn.execute(
                        update(notes)
                        .where(notes.c.tenant_id == tid, notes.c.id == row.id, notes.c.body_enc.is_(None))
                        .values(body_enc=blob, body=None)
                    )
                encrypted += len(rows)
            if encrypted and not dry_run:
                await append_audit_entry(
                    conn,
                    AuditWriteInput(
                        tenant_id=tid,
                        occurred_at=clock.now(),
                        actor_type=ActorType.SYSTEM,
                        actor_id="cli:encrypt-case-notes",
                        action="crypto.case_notes_encrypted",
                        entity_type="tenant",
                        entity_id=str(tid),
                        request_id=None,
                        payload={"notes_encrypted": encrypted, "kid": keyring.active_kid},
                    ),
                )
        report.tenants_processed += 1
        report.notes_encrypted += encrypted
        if encrypted:
            report.by_tenant[str(tid)] = encrypted
    return report
