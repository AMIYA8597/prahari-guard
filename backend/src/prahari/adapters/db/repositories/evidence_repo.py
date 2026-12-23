"""Postgres repository for tenant-isolated evidence_files metadata and audit entries."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import and_, insert, select, update
from sqlalchemy.ext.asyncio import AsyncEngine

from prahari.adapters.db import tables
from prahari.adapters.db.audit import AuditWriteInput, append_audit_entry
from prahari.adapters.db.uow import tenant_tx
from prahari.core.errors import ConflictError, NotFoundError
from prahari.domain.enums import ActorType
from prahari.domain.evidence import EvidenceQuarantineStatus
from prahari.ports.evidence import (
    EvidenceAuditActor,
    EvidenceFileRecord,
    EvidenceRepository,
    EvidenceScanUpdate,
)


def _not_found(detail: str) -> NotFoundError:
    return NotFoundError(detail)


def _row_to_record(row: Any) -> EvidenceFileRecord:
    return EvidenceFileRecord(
        id=row.id,
        tenant_id=row.tenant_id,
        case_id=row.case_id,
        original_filename=row.original_filename,
        sanitized_filename=row.sanitized_filename,
        declared_content_type=row.declared_content_type,
        detected_mime_type=row.detected_mime_type,
        size_bytes=int(row.size_bytes),
        sha256_hex=row.sha256_hex,
        storage_key=row.storage_key,
        quarantine_status=EvidenceQuarantineStatus(row.quarantine_status),
        scan_engine=row.scan_engine,
        scan_verdict=row.scan_verdict,
        rejection_reason=row.rejection_reason,
        uploaded_by=row.uploaded_by,
        uploaded_at=row.uploaded_at,
        scanned_at=row.scanned_at,
        reviewed_by=row.reviewed_by,
        reviewed_at=row.reviewed_at,
    )


class PostgresEvidenceRepository(EvidenceRepository):
    """Async SQLAlchemy Core implementation of EvidenceRepository under tenant_tx."""

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def case_exists_for_tenant(self, tenant_id: UUID, case_id: UUID) -> bool:
        async with tenant_tx(self._engine, tenant_id) as conn:
            row = (
                await conn.execute(
                    select(tables.cases.c.id)
                    .where(and_(tables.cases.c.tenant_id == tenant_id, tables.cases.c.id == case_id))
                    .limit(1)
                )
            ).first()
            return row is not None

    async def create_record(
        self,
        record: EvidenceFileRecord,
        *,
        audit_actor: EvidenceAuditActor,
    ) -> EvidenceFileRecord:
        async with tenant_tx(self._engine, record.tenant_id) as conn:
            await conn.execute(
                insert(tables.evidence_files).values(
                    id=record.id,
                    tenant_id=record.tenant_id,
                    case_id=record.case_id,
                    original_filename=record.original_filename,
                    sanitized_filename=record.sanitized_filename,
                    declared_content_type=record.declared_content_type,
                    detected_mime_type=record.detected_mime_type,
                    size_bytes=record.size_bytes,
                    sha256_hex=record.sha256_hex,
                    storage_key=record.storage_key,
                    quarantine_status=record.quarantine_status.value,
                    scan_engine=record.scan_engine,
                    scan_verdict=record.scan_verdict,
                    rejection_reason=record.rejection_reason,
                    uploaded_by=record.uploaded_by,
                    uploaded_at=record.uploaded_at,
                    scanned_at=record.scanned_at,
                    reviewed_by=record.reviewed_by,
                    reviewed_at=record.reviewed_at,
                )
            )
            await append_audit_entry(
                conn,
                AuditWriteInput(
                    tenant_id=record.tenant_id,
                    occurred_at=record.uploaded_at,
                    actor_type=ActorType(audit_actor.actor_type),
                    actor_id=audit_actor.actor_id,
                    action="evidence.uploaded",
                    entity_type="evidence_file",
                    entity_id=str(record.id),
                    request_id=audit_actor.request_id,
                    payload={
                        "case_id": str(record.case_id),
                        "detected_mime_type": record.detected_mime_type,
                        "size_bytes": record.size_bytes,
                        "sha256_hex": record.sha256_hex,
                        "quarantine_status": record.quarantine_status.value,
                    },
                ),
            )
            return record

    async def get_record(self, tenant_id: UUID, file_id: UUID) -> EvidenceFileRecord | None:
        async with tenant_tx(self._engine, tenant_id) as conn:
            row = (
                await conn.execute(
                    select(tables.evidence_files)
                    .where(
                        and_(
                            tables.evidence_files.c.tenant_id == tenant_id,
                            tables.evidence_files.c.id == file_id,
                        )
                    )
                    .limit(1)
                )
            ).first()
            return _row_to_record(row) if row is not None else None

    async def list_for_case(self, tenant_id: UUID, case_id: UUID) -> list[EvidenceFileRecord]:
        async with tenant_tx(self._engine, tenant_id) as conn:
            rows = (
                await conn.execute(
                    select(tables.evidence_files)
                    .where(
                        and_(
                            tables.evidence_files.c.tenant_id == tenant_id,
                            tables.evidence_files.c.case_id == case_id,
                        )
                    )
                    .order_by(tables.evidence_files.c.uploaded_at.desc())
                )
            ).fetchall()
            return [_row_to_record(r) for r in rows]

    async def update_scan_status(self, update_data: EvidenceScanUpdate) -> EvidenceFileRecord:
        conds = [
            tables.evidence_files.c.tenant_id == update_data.tenant_id,
            tables.evidence_files.c.id == update_data.file_id,
        ]
        if update_data.expected_status is not None:
            conds.append(tables.evidence_files.c.quarantine_status == update_data.expected_status.value)
        async with tenant_tx(self._engine, update_data.tenant_id) as conn:
            row = (
                await conn.execute(
                    update(tables.evidence_files)
                    .where(and_(*conds))
                    .values(
                        quarantine_status=update_data.status.value,
                        storage_key=update_data.storage_key,
                        scan_engine=update_data.scan_engine,
                        scan_verdict=update_data.scan_verdict,
                        rejection_reason=update_data.rejection_reason,
                        scanned_at=update_data.scanned_at,
                        reviewed_by=update_data.reviewed_by,
                        reviewed_at=update_data.reviewed_at,
                    )
                    .returning(tables.evidence_files)
                )
            ).first()
            if row is None:
                exists = (
                    await conn.execute(
                        select(tables.evidence_files.c.id).where(
                            tables.evidence_files.c.tenant_id == update_data.tenant_id,
                            tables.evidence_files.c.id == update_data.file_id,
                        )
                    )
                ).first()
                if exists is None:
                    msg = "Evidence file not found"
                    raise NotFoundError(msg)
                msg = "Evidence file status changed concurrently; reload and retry"
                raise ConflictError(msg)
            await append_audit_entry(
                conn,
                AuditWriteInput(
                    tenant_id=update_data.tenant_id,
                    occurred_at=update_data.scanned_at,
                    actor_type=ActorType(update_data.audit_actor.actor_type),
                    actor_id=update_data.audit_actor.actor_id,
                    action=update_data.audit_action,
                    entity_type="evidence_file",
                    entity_id=str(update_data.file_id),
                    request_id=update_data.audit_actor.request_id,
                    payload={
                        "quarantine_status": update_data.status.value,
                        "scan_engine": update_data.scan_engine,
                        "scan_verdict": update_data.scan_verdict,
                        "rejection_reason": update_data.rejection_reason,
                    },
                ),
            )
            return _row_to_record(row)
