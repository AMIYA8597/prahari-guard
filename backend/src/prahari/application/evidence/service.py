"""Application service orchestrating quarantined case-evidence uploads, scans, and downloads."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from prahari.application.authz import authorize
from prahari.core.clock import Clock
from prahari.core.errors import ConflictError, NotFoundError
from prahari.core.ids import new_id
from prahari.core.logging import emit_security_event
from prahari.domain.authz import AuthzResource, Principal
from prahari.domain.evidence import (
    MAX_EVIDENCE_BYTES,
    EvidenceQuarantineStatus,
    assert_download_allowed,
    validate_evidence_upload,
)
from prahari.ports.evidence import (
    EvidenceAuditActor,
    EvidenceBlobStorePort,
    EvidenceFileRecord,
    EvidenceRepository,
    EvidenceScanUpdate,
    MalwareScannerPort,
)


@dataclass(frozen=True, slots=True)
class EvidenceActor:
    """Calling principal context mapped for audit attribution."""

    principal: Principal
    actor_type: str
    actor_id: str
    request_id: str | None


class EvidenceService:
    """Coordinates fail-closed evidence upload, quarantine scanning, and authorised download."""

    def __init__(
        self,
        *,
        repo: EvidenceRepository,
        store: EvidenceBlobStorePort,
        scanner: MalwareScannerPort,
        clock: Clock,
        max_bytes: int = MAX_EVIDENCE_BYTES,
    ) -> None:
        self._repo = repo
        self._store = store
        self._scanner = scanner
        self._clock = clock
        self._max_bytes = max_bytes

    async def upload_evidence(
        self,
        *,
        actor: EvidenceActor,
        case_id: UUID,
        filename: str,
        declared_content_type: str | None,
        payload: bytes,
    ) -> EvidenceFileRecord:
        tenant_id = actor.principal.tenant_id
        if not await self._repo.case_exists_for_tenant(tenant_id, case_id):
            msg = "Case not found"
            raise NotFoundError(msg)

        validated = validate_evidence_upload(
            filename=filename,
            declared_content_type=declared_content_type,
            payload=payload,
            max_bytes=self._max_bytes,
        )
        file_id = new_id()
        now = self._clock.now()
        quarantine_key = await self._store.put_quarantined(
            tenant_id=tenant_id,
            file_id=file_id,
            payload=payload,
        )

        initial = EvidenceFileRecord(
            id=file_id,
            tenant_id=tenant_id,
            case_id=case_id,
            original_filename=validated.original_filename,
            sanitized_filename=validated.sanitized_filename,
            declared_content_type=validated.declared_content_type,
            detected_mime_type=validated.detected_mime_type,
            size_bytes=validated.size_bytes,
            sha256_hex=validated.sha256_hex,
            storage_key=quarantine_key,
            quarantine_status=EvidenceQuarantineStatus.QUARANTINED,
            scan_engine=None,
            scan_verdict=None,
            rejection_reason=None,
            uploaded_by=actor.principal.principal_id,
            uploaded_at=now,
            scanned_at=None,
            reviewed_by=None,
            reviewed_at=None,
        )
        audit_actor = EvidenceAuditActor(
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            request_id=actor.request_id,
        )
        await self._repo.create_record(initial, audit_actor=audit_actor)
        await self._repo.update_scan_status(
            EvidenceScanUpdate(
                tenant_id=tenant_id,
                file_id=file_id,
                status=EvidenceQuarantineStatus.SCANNING,
                storage_key=quarantine_key,
                scan_engine="pending",
                scan_verdict="SCANNING",
                rejection_reason=None,
                scanned_at=now,
                reviewed_by=None,
                reviewed_at=None,
                audit_actor=EvidenceAuditActor(
                    actor_type="SYSTEM",
                    actor_id="scanner:dispatch",
                    request_id=actor.request_id,
                ),
                audit_action="evidence.scanning",
            )
        )

        try:
            scan = await self._scanner.scan_bytes(
                filename=validated.sanitized_filename,
                mime_type=validated.detected_mime_type,
                payload=payload,
            )
        except Exception as exc:
            emit_security_event(
                "evidence_scanner_exception_fail_closed",
                outcome="quarantined",
                severity="error",
                tenant_id=str(tenant_id),
                case_id=str(case_id),
                file_id=str(file_id),
                error_type=type(exc).__name__,
            )
            return await self._repo.update_scan_status(
                EvidenceScanUpdate(
                    tenant_id=tenant_id,
                    file_id=file_id,
                    status=EvidenceQuarantineStatus.QUARANTINED,
                    storage_key=quarantine_key,
                    scan_engine="scanner-exception",
                    scan_verdict="SCAN_ERROR",
                    rejection_reason="Malware scanner raised an error; file held in QUARANTINED state",
                    scanned_at=self._clock.now(),
                    reviewed_by=None,
                    reviewed_at=None,
                    audit_actor=EvidenceAuditActor(
                        actor_type="SYSTEM",
                        actor_id="scanner:exception",
                        request_id=actor.request_id,
                    ),
                    audit_action="evidence.quarantined",
                )
            )
        scanned_at = self._clock.now()
        scanner_actor = EvidenceAuditActor(
            actor_type="SYSTEM",
            actor_id=f"scanner:{scan.engine}",
            request_id=actor.request_id,
        )

        if scan.available and scan.clean:
            approved_key = await self._store.promote_to_approved(tenant_id=tenant_id, file_id=file_id)
            return await self._repo.update_scan_status(
                EvidenceScanUpdate(
                    tenant_id=tenant_id,
                    file_id=file_id,
                    status=EvidenceQuarantineStatus.APPROVED,
                    storage_key=approved_key,
                    scan_engine=scan.engine,
                    scan_verdict=scan.verdict,
                    rejection_reason=None,
                    scanned_at=scanned_at,
                    reviewed_by=None,
                    reviewed_at=None,
                    audit_actor=scanner_actor,
                    audit_action="evidence.approved",
                )
            )

        if scan.available and not scan.clean:
            emit_security_event(
                "evidence_malware_rejected",
                outcome="rejected",
                severity="error",
                tenant_id=str(tenant_id),
                case_id=str(case_id),
                file_id=str(file_id),
                engine=scan.engine,
                verdict=scan.verdict,
            )
            await self._store.delete_quarantined(tenant_id=tenant_id, file_id=file_id)
            return await self._repo.update_scan_status(
                EvidenceScanUpdate(
                    tenant_id=tenant_id,
                    file_id=file_id,
                    status=EvidenceQuarantineStatus.REJECTED,
                    storage_key=quarantine_key,
                    scan_engine=scan.engine,
                    scan_verdict=scan.verdict,
                    rejection_reason=scan.detail or "Malware signature detected",
                    scanned_at=scanned_at,
                    reviewed_by=None,
                    reviewed_at=None,
                    audit_actor=scanner_actor,
                    audit_action="evidence.rejected",
                )
            )

        emit_security_event(
            "evidence_quarantined_fail_closed",
            outcome="quarantined",
            severity="warning",
            tenant_id=str(tenant_id),
            case_id=str(case_id),
            file_id=str(file_id),
            engine=scan.engine,
            verdict=scan.verdict,
        )
        return await self._repo.update_scan_status(
            EvidenceScanUpdate(
                tenant_id=tenant_id,
                file_id=file_id,
                status=EvidenceQuarantineStatus.QUARANTINED,
                storage_key=quarantine_key,
                scan_engine=scan.engine,
                scan_verdict=scan.verdict,
                rejection_reason=scan.detail,
                scanned_at=scanned_at,
                reviewed_by=None,
                reviewed_at=None,
                audit_actor=scanner_actor,
                audit_action="evidence.quarantined",
            )
        )

    async def list_case_evidence(
        self,
        *,
        tenant_id: UUID,
        case_id: UUID,
    ) -> list[EvidenceFileRecord]:
        if not await self._repo.case_exists_for_tenant(tenant_id, case_id):
            msg = "Case not found"
            raise NotFoundError(msg)
        return await self._repo.list_for_case(tenant_id, case_id)

    async def download_evidence(
        self,
        *,
        tenant_id: UUID,
        file_id: UUID,
    ) -> tuple[EvidenceFileRecord, bytes]:
        record = await self._repo.get_record(tenant_id, file_id)
        if record is None:
            msg = "Evidence file not found"
            raise NotFoundError(msg)
        assert_download_allowed(record.quarantine_status)
        payload = await self._store.read_approved(tenant_id=tenant_id, file_id=file_id)
        return record, payload

    async def record_scan_verdict(
        self,
        *,
        actor: EvidenceActor,
        file_id: UUID,
        approved: bool,
        reason: str | None,
    ) -> EvidenceFileRecord:
        tenant_id = actor.principal.tenant_id
        record = await self._repo.get_record(tenant_id, file_id)
        if record is None:
            msg = "Evidence file not found"
            raise NotFoundError(msg)
        authorize(
            actor=actor.principal,
            action="evidence.scan",
            resource=AuthzResource(
                kind="evidence",
                tenant_id=tenant_id,
                resource_id=str(file_id),
                created_by=record.uploaded_by,
            ),
        )
        now = self._clock.now()
        audit_actor = EvidenceAuditActor(
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            request_id=actor.request_id,
        )
        if approved:
            if record.quarantine_status == EvidenceQuarantineStatus.REJECTED:
                msg = "Rejected evidence cannot be approved"
                raise ConflictError(msg)
            approved_key = await self._store.promote_to_approved(tenant_id=tenant_id, file_id=file_id)
            return await self._repo.update_scan_status(
                EvidenceScanUpdate(
                    tenant_id=tenant_id,
                    file_id=file_id,
                    status=EvidenceQuarantineStatus.APPROVED,
                    storage_key=approved_key,
                    scan_engine="manual-security-review",
                    scan_verdict="APPROVED",
                    rejection_reason=None,
                    scanned_at=now,
                    reviewed_by=actor.principal.principal_id,
                    reviewed_at=now,
                    audit_actor=audit_actor,
                    audit_action="evidence.manually_approved",
                )
            )

        await self._store.delete_quarantined(tenant_id=tenant_id, file_id=file_id)
        emit_security_event(
            "evidence_manual_rejected",
            outcome="rejected",
            severity="warning",
            tenant_id=str(tenant_id),
            file_id=str(file_id),
            reviewed_by=actor.principal.principal_id,
        )
        return await self._repo.update_scan_status(
            EvidenceScanUpdate(
                tenant_id=tenant_id,
                file_id=file_id,
                status=EvidenceQuarantineStatus.REJECTED,
                storage_key=record.storage_key,
                scan_engine="manual-security-review",
                scan_verdict="REJECTED",
                rejection_reason=reason or "Rejected by compliance review",
                scanned_at=now,
                reviewed_by=actor.principal.principal_id,
                reviewed_at=now,
                audit_actor=audit_actor,
                audit_action="evidence.manually_rejected",
            )
        )
