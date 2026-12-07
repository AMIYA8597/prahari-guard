"""Case evidence upload, quarantine listing, manual scan review, and download endpoints."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Request, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field

from prahari.adapters.db.repositories.evidence_repo import PostgresEvidenceRepository
from prahari.adapters.storage.local_evidence import (
    FailClosedMalwareScanner,
    LocalQuarantinedEvidenceStore,
)
from prahari.api.security import get_clock, get_db_engine, require
from prahari.api.v1.deps_b6 import actor_from_principal
from prahari.application.evidence.service import EvidenceActor, EvidenceService
from prahari.core.errors import ValidationError
from prahari.domain.authz import Permission, Principal
from prahari.domain.evidence import MAX_EVIDENCE_BYTES
from prahari.ports.evidence import EvidenceFileRecord
from prahari.settings import Settings

router = APIRouter(prefix="/v1", tags=["evidence"])
_READ_CHUNK_BYTES = 64 * 1024


class EvidenceFileOut(BaseModel):
    """Sanitized evidence metadata response (never reveals internal filesystem path)."""

    model_config = ConfigDict(extra="forbid")

    id: UUID
    case_id: UUID
    filename: str
    detected_mime_type: str
    size_bytes: int
    sha256_hex: str
    quarantine_status: str
    scan_engine: str | None = None
    scan_verdict: str | None = None
    rejection_reason: str | None = None
    uploaded_at: datetime
    scanned_at: datetime | None = None


class EvidenceListOut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[EvidenceFileOut]


class EvidenceScanVerdictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approved: bool
    reason: str | None = Field(default=None, min_length=3, max_length=500)


def _to_out(rec: EvidenceFileRecord) -> EvidenceFileOut:
    return EvidenceFileOut(
        id=rec.id,
        case_id=rec.case_id,
        filename=rec.sanitized_filename,
        detected_mime_type=rec.detected_mime_type,
        size_bytes=rec.size_bytes,
        sha256_hex=rec.sha256_hex,
        quarantine_status=rec.quarantine_status.value,
        scan_engine=rec.scan_engine,
        scan_verdict=rec.scan_verdict,
        rejection_reason=rec.rejection_reason,
        uploaded_at=rec.uploaded_at,
        scanned_at=rec.scanned_at,
    )


def _evidence_service(request: Request) -> EvidenceService:
    settings: Settings = request.app.state.settings
    repo = getattr(request.app.state, "evidence_repo", None)
    if repo is None:
        repo = PostgresEvidenceRepository(get_db_engine(request))
        request.app.state.evidence_repo = repo

    store = getattr(request.app.state, "evidence_store", None)
    if store is None:
        store = LocalQuarantinedEvidenceStore(Path(settings.EVIDENCE_STORAGE_ROOT))
        request.app.state.evidence_store = store

    scanner = getattr(request.app.state, "evidence_scanner", None)
    if scanner is None:
        scanner = FailClosedMalwareScanner(
            clamd_host=settings.CLAMD_HOST,
            clamd_port=settings.CLAMD_PORT,
            clamd_socket=settings.CLAMD_SOCKET,
            timeout_seconds=settings.EVIDENCE_SCAN_TIMEOUT_SECONDS,
            allow_signature_only_when_no_clam=False,
        )
        request.app.state.evidence_scanner = scanner

    return EvidenceService(
        repo=repo,
        store=store,
        scanner=scanner,
        clock=get_clock(request),
    )


async def _read_bounded_upload(upload: UploadFile, *, max_bytes: int = MAX_EVIDENCE_BYTES) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await upload.read(_READ_CHUNK_BYTES)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            msg = f"Uploaded evidence exceeds maximum size of {max_bytes} bytes"
            raise ValidationError(msg)
        chunks.append(chunk)
    return b"".join(chunks)


def _actor(request: Request, principal: Principal) -> EvidenceActor:
    actor_type, actor_id = actor_from_principal(principal)
    return EvidenceActor(
        principal=principal,
        actor_type=actor_type,
        actor_id=actor_id,
        request_id=getattr(request.state, "request_id", None),
    )


@router.post("/cases/{case_id}/evidence", response_model=EvidenceFileOut, status_code=201)
async def upload_case_evidence(
    case_id: UUID,
    request: Request,
    principal: Annotated[Principal, Depends(require(Permission.CASES_WRITE))],
    file: Annotated[UploadFile, File(...)],
) -> EvidenceFileOut:
    payload = await _read_bounded_upload(file, max_bytes=MAX_EVIDENCE_BYTES)
    if not file.filename:
        msg = "Uploaded file must include a filename"
        raise ValidationError(msg)
    svc = _evidence_service(request)
    record = await svc.upload_evidence(
        actor=_actor(request, principal),
        case_id=case_id,
        filename=file.filename,
        declared_content_type=file.content_type,
        payload=payload,
    )
    return _to_out(record)


@router.get("/cases/{case_id}/evidence", response_model=EvidenceListOut)
async def list_case_evidence(
    case_id: UUID,
    request: Request,
    principal: Annotated[Principal, Depends(require(Permission.CASES_READ))],
) -> EvidenceListOut:
    svc = _evidence_service(request)
    items = await svc.list_case_evidence(tenant_id=principal.tenant_id, case_id=case_id)
    return EvidenceListOut(items=[_to_out(item) for item in items])


@router.get("/evidence/{file_id}/download")
async def download_case_evidence(
    file_id: UUID,
    request: Request,
    principal: Annotated[Principal, Depends(require(Permission.CASES_READ))],
) -> Response:
    svc = _evidence_service(request)
    record, payload = await svc.download_evidence(tenant_id=principal.tenant_id, file_id=file_id)
    return Response(
        content=payload,
        media_type=record.detected_mime_type,
        headers={
            "Content-Disposition": f'attachment; filename="{record.sanitized_filename}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


@router.post("/admin/evidence/{file_id}:scan-result", response_model=EvidenceFileOut)
async def submit_evidence_scan_result(
    file_id: UUID,
    body: EvidenceScanVerdictRequest,
    request: Request,
    principal: Annotated[Principal, Depends(require(Permission.ADMIN_USERS))],
) -> EvidenceFileOut:
    svc = _evidence_service(request)
    record = await svc.record_scan_verdict(
        actor=_actor(request, principal),
        file_id=file_id,
        approved=body.approved,
        reason=body.reason,
    )
    return _to_out(record)
