"""Pure unit tests for domain.evidence (filename sanitization, MIME sniffing, quarantine checks)."""

from __future__ import annotations

import pytest

from prahari.core.errors import ConflictError, ValidationError
from prahari.domain.evidence import (
    EvidenceQuarantineStatus,
    assert_download_allowed,
    sanitize_evidence_filename,
    sniff_mime_type,
    validate_evidence_upload,
)


def test_sanitize_filename_edge_cases() -> None:
    assert sanitize_evidence_filename("  C:\\temp\\fraud proof (v1).pdf ") == "fraud_proof_v1_.pdf"

    for bad in ("", "   ", ".", "..", "a/../b.pdf", "bad\x00name.txt", "x..y.pdf", "___", "a" * 130 + ".txt"):
        with pytest.raises(ValidationError):
            sanitize_evidence_filename(bad)


def test_sniff_mime_type_all_branches() -> None:
    assert sniff_mime_type(b"%PDF-1.4\n...") == "application/pdf"
    assert sniff_mime_type(b"\x89PNG\r\n\x1a\nIHDR") == "image/png"
    assert sniff_mime_type(b"\xff\xd8\xff\xe1") == "image/jpeg"
    assert sniff_mime_type(b"Pure ASCII text log\nline 2") == "text/plain"

    for bad_payload in (
        b"",
        b"MZ\x90\x00",
        b"\x7fELF\x01",
        b"\xca\xfe\xba\xbe",
        b"PK\x03\x04",
        b"%!PS-Adobe-3.0",
        b"null\x00bytes",
        b"  <svg xmlns='http://www.w3.org/2000/svg'>",
        b"<!DOCTYPE html><script>alert(1)</script>",
        b"hello <script>x</script>",
        (b"safe prefix line\n" * 60) + b"\n<script>alert(1)</script>",
        b"%PDF-1.7\n1 0 obj << /OpenAction /JavaScript >>\n",
        b"Rar!\x1a\x07\x00",
        b"\x1f\x8b\x08\x00",
        b"\xff\xfe\xfd\x80",
    ):
        with pytest.raises(ValidationError):
            sniff_mime_type(bad_payload)


def test_validate_evidence_upload_and_download_guard() -> None:
    valid = validate_evidence_upload(
        filename="proof.pdf",
        declared_content_type="application/pdf; charset=binary",
        payload=b"%PDF-1.7\ncontent",
    )
    assert valid.detected_mime_type == "application/pdf"
    assert len(valid.sha256_hex) == 64

    # Generic octet-stream is allowed if magic bytes match extension
    valid_oct = validate_evidence_upload(
        filename="img.png",
        declared_content_type="application/octet-stream",
        payload=b"\x89PNG\r\n\x1a\n\x00\x00",
    )
    assert valid_oct.detected_mime_type == "image/png"

    with pytest.raises(ValidationError):
        validate_evidence_upload(filename="empty.txt", declared_content_type="text/plain", payload=b"")
    with pytest.raises(ValidationError):
        validate_evidence_upload(
            filename="big.txt",
            declared_content_type="text/plain",
            payload=b"a" * 20,
            max_bytes=10,
        )
    with pytest.raises(ValidationError):
        validate_evidence_upload(
            filename="mismatch.png",
            declared_content_type="image/png",
            payload=b"%PDF-1.7\ndata",
        )
    with pytest.raises(ValidationError):
        validate_evidence_upload(
            filename="spoofed.pdf",
            declared_content_type="image/png",
            payload=b"%PDF-1.7\ndata",
        )

    assert_download_allowed(EvidenceQuarantineStatus.APPROVED)
    for blocked in (
        EvidenceQuarantineStatus.UPLOADED,
        EvidenceQuarantineStatus.QUARANTINED,
        EvidenceQuarantineStatus.SCANNING,
        EvidenceQuarantineStatus.REJECTED,
    ):
        with pytest.raises(ConflictError):
            assert_download_allowed(blocked)
