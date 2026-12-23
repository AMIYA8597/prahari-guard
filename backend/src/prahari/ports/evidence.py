"""Ports and DTOs for quarantined evidence storage, malware scanning, and repository access."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from prahari.domain.evidence import EvidenceQuarantineStatus


@dataclass(frozen=True, slots=True)
class EvidenceFileRecord:
    """Metadata for an uploaded case-evidence artifact."""

    id: UUID
    tenant_id: UUID
    case_id: UUID
    original_filename: str
    sanitized_filename: str
    declared_content_type: str
    detected_mime_type: str
    size_bytes: int
    sha256_hex: str
    storage_key: str
    quarantine_status: EvidenceQuarantineStatus
    scan_engine: str | None
    scan_verdict: str | None
    rejection_reason: str | None
    uploaded_by: str
    uploaded_at: datetime
    scanned_at: datetime | None
    reviewed_by: str | None
    reviewed_at: datetime | None


@dataclass(frozen=True, slots=True)
class EvidenceAuditActor:
    """Audit attribution parameters for evidence persistence calls."""

    actor_type: str
    actor_id: str
    request_id: str | None


@dataclass(frozen=True, slots=True)
class EvidenceScanUpdate:
    """Grouped scan verdict update persisted atomically alongside audit_log."""

    tenant_id: UUID
    file_id: UUID
    status: EvidenceQuarantineStatus
    storage_key: str
    scan_engine: str
    scan_verdict: str
    rejection_reason: str | None
    scanned_at: datetime
    reviewed_by: str | None
    reviewed_at: datetime | None
    audit_actor: EvidenceAuditActor
    audit_action: str
    # Compare-and-set guard: when set, the update applies only if the stored status still
    # equals this value; otherwise the repository raises ConflictError.
    expected_status: EvidenceQuarantineStatus | None = None


@dataclass(frozen=True, slots=True)
class MalwareScanResult:
    """Result returned by a malware scanner adapter (must fail closed when unavailable)."""

    available: bool
    clean: bool
    engine: str
    verdict: str
    detail: str | None = None


class MalwareScannerPort(Protocol):
    """Port for scanning quarantined evidence bytes prior to approval."""

    async def scan_bytes(
        self,
        *,
        filename: str,
        mime_type: str,
        payload: bytes,
    ) -> MalwareScanResult: ...


class EvidenceBlobStorePort(Protocol):
    """Isolated storage port separating quarantined blobs from approved downloadable blobs."""

    async def put_quarantined(self, *, tenant_id: UUID, file_id: UUID, payload: bytes) -> str: ...

    async def promote_to_approved(self, *, tenant_id: UUID, file_id: UUID) -> str:
        """Move the blob from quarantine to the approved area.

        Idempotent: if the blob is already approved (a previous attempt moved it but the
        metadata update did not commit) it returns the approved key instead of failing.
        """
        ...

    async def read_approved(self, *, tenant_id: UUID, file_id: UUID) -> bytes: ...

    async def delete_quarantined(self, *, tenant_id: UUID, file_id: UUID) -> None: ...

    async def delete_approved(self, *, tenant_id: UUID, file_id: UUID) -> None: ...


class EvidenceRepository(Protocol):
    """Persistence port for tenant-scoped evidence metadata."""

    async def case_exists_for_tenant(self, tenant_id: UUID, case_id: UUID) -> bool: ...

    async def create_record(
        self,
        record: EvidenceFileRecord,
        *,
        audit_actor: EvidenceAuditActor,
    ) -> EvidenceFileRecord: ...

    async def get_record(self, tenant_id: UUID, file_id: UUID) -> EvidenceFileRecord | None: ...

    async def list_for_case(self, tenant_id: UUID, case_id: UUID) -> list[EvidenceFileRecord]: ...

    async def update_scan_status(self, update_data: EvidenceScanUpdate) -> EvidenceFileRecord: ...
