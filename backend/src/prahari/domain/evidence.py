"""Pure domain rules for quarantined case-evidence uploads, MIME sniffing, and downloads."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from enum import StrEnum
from pathlib import PurePosixPath, PureWindowsPath

from prahari.core.errors import ConflictError, ValidationError


class EvidenceQuarantineStatus(StrEnum):
    """Quarantine lifecycle states enforced before any evidence download or AI ingestion."""

    UPLOADED = "UPLOADED"
    QUARANTINED = "QUARANTINED"
    SCANNING = "SCANNING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


ALLOWED_EVIDENCE_MIME_TYPES: frozenset[str] = frozenset(
    {
        "application/pdf",
        "image/png",
        "image/jpeg",
        "text/plain",
    }
)

MIME_TO_EXTENSIONS: dict[str, frozenset[str]] = {
    "application/pdf": frozenset({".pdf"}),
    "image/png": frozenset({".png"}),
    "image/jpeg": frozenset({".jpg", ".jpeg"}),
    "text/plain": frozenset({".txt", ".log", ".csv"}),
}

MAX_EVIDENCE_BYTES: int = 10 * 1024 * 1024
_MAX_FILENAME_LEN: int = 128

_FILENAME_SAFE_RE = re.compile(r"[^A-Za-z0-9._-]+")
_DANGEROUS_TEXT_PREFIXES: tuple[bytes, ...] = (
    b"<svg",
    b"<?xml",
    b"<html",
    b"<!doctype html",
    b"<script",
    b"<?php",
    b"#!",
)
_DANGEROUS_TEXT_MARKERS: tuple[bytes, ...] = (
    b"<script",
    b"<svg",
    b"<iframe",
    b"javascript:",
    b"onerror=",
    b"onload=",
)
_DANGEROUS_PDF_MARKERS: tuple[bytes, ...] = (
    b"/javascript",
    b"/js",
    b"/openaction",
    b"/launch",
    b"/embeddedfile",
    b"/richmedia",
)


@dataclass(frozen=True, slots=True)
class ValidatedEvidenceUpload:
    """Validated metadata computed from untrusted uploaded evidence bytes."""

    original_filename: str
    sanitized_filename: str
    declared_content_type: str
    detected_mime_type: str
    size_bytes: int
    sha256_hex: str


def sanitize_evidence_filename(raw_filename: str) -> str:
    """Normalize an uploaded filename against traversal, control chars, and double-dot tricks."""
    if "\x00" in raw_filename:
        msg = "Filename contains null byte"
        raise ValidationError(msg)
    if ".." in raw_filename:
        msg = "Invalid evidence filename: path traversal sequence rejected"
        raise ValidationError(msg)
    base = PurePosixPath(PureWindowsPath(raw_filename.strip()).name).name
    if not base or base in {".", ".."}:
        msg = "Invalid evidence filename"
        raise ValidationError(msg)
    cleaned = _FILENAME_SAFE_RE.sub("_", base).strip("._")
    if not cleaned or len(cleaned) > _MAX_FILENAME_LEN:
        msg = "Evidence filename must be 1..128 safe characters"
        raise ValidationError(msg)
    return cleaned


def sniff_mime_type(payload: bytes) -> str:
    """Infer MIME type strictly from magic bytes and safe UTF-8 text checks."""
    if not payload:
        msg = "Uploaded evidence file is empty"
        raise ValidationError(msg)

    if payload.startswith(b"%PDF-"):
        lowered_pdf = payload.lower()
        if any(marker in lowered_pdf for marker in _DANGEROUS_PDF_MARKERS):
            msg = "PDF with embedded scripts, actions, or embedded files is not permitted"
            raise ValidationError(msg)
        return "application/pdf"
    if payload.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if payload.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"

    if (
        payload.startswith(b"MZ")
        or payload.startswith(b"\x7fELF")
        or payload.startswith(b"\xca\xfe\xba\xbe")
        or payload.startswith(b"PK\x03\x04")
        or payload.startswith(b"Rar!\x1a\x07")
        or payload.startswith(b"\x1f\x8b")
        or payload.startswith(b"BZh")
        or payload.startswith(b"7z\xbc\xaf\x27\x1c")
        or payload.startswith(b"%!PS")
    ):
        msg = "Executable, archive, or PostScript payload is not permitted"
        raise ValidationError(msg)

    if b"\x00" in payload:
        msg = "Unrecognized binary format rejected"
        raise ValidationError(msg)

    lowered_text = payload.lower()
    sample = lowered_text[:512].lstrip()
    if any(sample.startswith(prefix) for prefix in _DANGEROUS_TEXT_PREFIXES):
        msg = "Active script or markup payload is not permitted as plain text"
        raise ValidationError(msg)
    if any(marker in lowered_text for marker in _DANGEROUS_TEXT_MARKERS):
        msg = "Embedded script/SVG markup is not permitted"
        raise ValidationError(msg)

    try:
        payload.decode("utf-8")
    except UnicodeDecodeError as exc:
        msg = "Unsupported or malformed binary evidence content"
        raise ValidationError(msg) from exc
    return "text/plain"


def validate_evidence_upload(
    *,
    filename: str,
    declared_content_type: str | None,
    payload: bytes,
    max_bytes: int = MAX_EVIDENCE_BYTES,
) -> ValidatedEvidenceUpload:
    """Validate uploaded evidence filename, size, magic bytes, extension, and SHA-256 digest."""
    if len(payload) == 0:
        msg = "Uploaded evidence file is empty"
        raise ValidationError(msg)
    if len(payload) > max_bytes:
        msg = f"Uploaded evidence exceeds maximum size of {max_bytes} bytes"
        raise ValidationError(msg)

    sanitized = sanitize_evidence_filename(filename)
    detected_mime = sniff_mime_type(payload)
    if detected_mime not in ALLOWED_EVIDENCE_MIME_TYPES:
        msg = f"Unsupported detected content type: {detected_mime}"
        raise ValidationError(msg)

    ext = PurePosixPath(sanitized).suffix.lower()
    allowed_exts = MIME_TO_EXTENSIONS.get(detected_mime, frozenset())
    if ext not in allowed_exts:
        msg = f"File extension '{ext or '<none>'}' does not match content type {detected_mime}"
        raise ValidationError(msg)

    normalized_declared = (declared_content_type or detected_mime).split(";", 1)[0].strip().lower()
    if normalized_declared and normalized_declared not in {
        detected_mime,
        "application/octet-stream",
    }:
        msg = f"Declared Content-Type '{normalized_declared}' mismatches detected '{detected_mime}'"
        raise ValidationError(msg)

    digest = hashlib.sha256(payload).hexdigest()
    return ValidatedEvidenceUpload(
        original_filename=sanitized,
        sanitized_filename=sanitized,
        declared_content_type=normalized_declared or detected_mime,
        detected_mime_type=detected_mime,
        size_bytes=len(payload),
        sha256_hex=digest,
    )


def assert_download_allowed(status: EvidenceQuarantineStatus) -> None:
    """Fail closed unless an evidence artifact has been cleanly approved."""
    if status != EvidenceQuarantineStatus.APPROVED:
        msg = f"Evidence download denied while quarantine_status={status.value}"
        raise ConflictError(msg)
