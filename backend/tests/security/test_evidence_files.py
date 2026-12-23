"""Milestone 4 security tests: quarantined uploads, MIME sniffing, malware fail-closed, isolation."""

from __future__ import annotations

import asyncio
import contextlib
import struct
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import jwt as pyjwt
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from prahari.adapters.auth.rate_limit import InMemoryGcraRateLimiter
from prahari.adapters.features.memory import InMemoryFeatureStore
from prahari.adapters.storage import local_evidence
from prahari.adapters.storage.local_evidence import (
    EICAR_TEST_SIGNATURE,
    FailClosedMalwareScanner,
    LocalQuarantinedEvidenceStore,
)
from prahari.api.security import JwksVerifier
from prahari.core.clock import MutableClock
from prahari.core.errors import ConflictError, NotFoundError
from prahari.core.ids import new_id
from prahari.domain.enums import Role, TenantKind
from prahari.domain.evidence import (
    sanitize_evidence_filename,
    sniff_mime_type,
    validate_evidence_upload,
)
from prahari.main import create_app
from prahari.ports.evidence import (
    EvidenceAuditActor,
    EvidenceFileRecord,
    EvidenceRepository,
    EvidenceScanUpdate,
    MalwareScannerPort,
    MalwareScanResult,
)
from tests.conftest import make_test_settings
from tests.factories.auth_fakes import (
    FakeAuthRepository,
    FakeIdempotencyStore,
    FakeNonceStore,
)


class FakeEvidenceRepository(EvidenceRepository):
    """In-memory tenant-scoped evidence repository for Milestone 4 API security tests."""

    def __init__(self, cases_by_tenant: dict[UUID, set[UUID]]) -> None:
        self._cases = cases_by_tenant
        self._files: dict[tuple[UUID, UUID], EvidenceFileRecord] = {}

    async def case_exists_for_tenant(self, tenant_id: UUID, case_id: UUID) -> bool:
        return case_id in self._cases.get(tenant_id, set())

    async def create_record(
        self,
        record: EvidenceFileRecord,
        *,
        audit_actor: EvidenceAuditActor,
    ) -> EvidenceFileRecord:
        del audit_actor
        self._files[(record.tenant_id, record.id)] = record
        return record

    async def get_record(self, tenant_id: UUID, file_id: UUID) -> EvidenceFileRecord | None:
        return self._files.get((tenant_id, file_id))

    async def list_for_case(self, tenant_id: UUID, case_id: UUID) -> list[EvidenceFileRecord]:
        return [
            rec for (tid, _fid), rec in self._files.items() if tid == tenant_id and rec.case_id == case_id
        ]

    async def update_scan_status(self, update_data: EvidenceScanUpdate) -> EvidenceFileRecord:
        existing = self._files.get((update_data.tenant_id, update_data.file_id))
        if existing is None:
            raise NotFoundError("Evidence file not found")
        if (
            update_data.expected_status is not None
            and existing.quarantine_status != update_data.expected_status
        ):
            raise ConflictError("Evidence file status changed concurrently; reload and retry")
        updated = EvidenceFileRecord(
            id=existing.id,
            tenant_id=existing.tenant_id,
            case_id=existing.case_id,
            original_filename=existing.original_filename,
            sanitized_filename=existing.sanitized_filename,
            declared_content_type=existing.declared_content_type,
            detected_mime_type=existing.detected_mime_type,
            size_bytes=existing.size_bytes,
            sha256_hex=existing.sha256_hex,
            storage_key=update_data.storage_key,
            quarantine_status=update_data.status,
            scan_engine=update_data.scan_engine,
            scan_verdict=update_data.scan_verdict,
            rejection_reason=update_data.rejection_reason,
            uploaded_by=existing.uploaded_by,
            uploaded_at=existing.uploaded_at,
            scanned_at=update_data.scanned_at,
            reviewed_by=update_data.reviewed_by,
            reviewed_at=update_data.reviewed_at,
        )
        self._files[(update_data.tenant_id, update_data.file_id)] = updated
        return updated


class CleanStubScanner(MalwareScannerPort):
    async def scan_bytes(self, *, filename: str, mime_type: str, payload: bytes) -> MalwareScanResult:
        del filename, mime_type
        if EICAR_TEST_SIGNATURE in payload:
            return MalwareScanResult(
                available=True,
                clean=False,
                engine="stub-av",
                verdict="INFECTED",
                detail="EICAR signature matched",
            )
        return MalwareScanResult(
            available=True,
            clean=True,
            engine="stub-av",
            verdict="CLEAN",
            detail="OK",
        )


_HS_SECRET = "m4-sec-test-hs256-secret-32-bytes!!"  # noqa: S105  # pragma: allowlist secret


def make_jwt_for_user(sub: UUID, now: datetime, iss: str) -> str:
    payload: dict[str, object] = {
        "sub": str(sub),
        "iss": iss,
        "aud": "authenticated",
        "iat": int(now.timestamp()) - 10,
        "nbf": int(now.timestamp()) - 10,
        "exp": int(now.timestamp()) + 600,
    }
    return str(pyjwt.encode(payload, _HS_SECRET, algorithm="HS256"))


def _build_evidence_app(
    tmp_path: Path,
    *,
    scanner: MalwareScannerPort | None = None,
) -> tuple[TestClient, UUID, UUID, UUID, UUID, UUID, datetime, str]:
    settings = make_test_settings(
        ENV="dev",
        SUPABASE_JWT_SECRET=SecretStr(_HS_SECRET),
        RATE_LIMIT_DEFAULT_PER_SEC=200,
        RATE_LIMIT_PREAUTH_PER_SEC=200,
    )
    clock = MutableClock(datetime(2026, 12, 5, 12, 0, tzinfo=UTC))
    app = create_app(settings)
    app.state.clock = clock

    auth_repo = FakeAuthRepository()
    tenant_a = new_id()
    tenant_b = new_id()
    auth_repo.register_tenant(tenant_a, "PRBA", TenantKind.BANK)
    auth_repo.register_tenant(tenant_b, "PRBB", TenantKind.BANK)

    analyst_a = new_id()
    admin_a = new_id()
    dual_user_a = new_id()
    analyst_b = new_id()
    case_a = new_id()

    auth_repo.memberships[(tenant_a, analyst_a, Role.ANALYST)] = ("Analyst A", True)
    auth_repo.memberships[(tenant_a, admin_a, Role.BANK_ADMIN)] = ("Admin A", True)
    auth_repo.memberships[(tenant_a, dual_user_a, Role.ANALYST)] = ("Dual User", True)
    auth_repo.memberships[(tenant_a, dual_user_a, Role.BANK_ADMIN)] = ("Dual User", True)
    auth_repo.memberships[(tenant_b, analyst_b, Role.ANALYST)] = ("Analyst B", True)

    app.state.auth_repo = auth_repo
    app.state.nonce_store = FakeNonceStore()
    app.state.idempotency_store = FakeIdempotencyStore()
    app.state.rate_limiter = InMemoryGcraRateLimiter()
    app.state.feature_store = InMemoryFeatureStore()
    app.state.jwks_verifier = JwksVerifier(settings=settings, clock=clock)
    app.state.evidence_repo = FakeEvidenceRepository({tenant_a: {case_a}})
    app.state.evidence_store = LocalQuarantinedEvidenceStore(tmp_path)
    app.state.evidence_scanner = scanner or FailClosedMalwareScanner(allow_signature_only_when_no_clam=False)
    return (
        TestClient(app),
        case_a,
        analyst_a,
        admin_a,
        dual_user_a,
        analyst_b,
        clock.now(),
        settings.effective_jwt_issuer,
    )


def test_filename_sanitization_and_magic_byte_validation() -> None:
    assert sanitize_evidence_filename("C:\\fakepath\\bank stmt (1).pdf") == "bank_stmt_1_.pdf"

    for bad_name in ("../../etc/passwd", "subdir/../../evil.pdf", "null\x00byte.pdf", "a..b.txt", "."):
        with pytest.raises(Exception, match=r"filename|null"):
            sanitize_evidence_filename(bad_name)

    assert sniff_mime_type(b"%PDF-1.7\n1 0 obj\n") == "application/pdf"
    assert sniff_mime_type(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR") == "image/png"
    assert sniff_mime_type(b"\xff\xd8\xff\xe0\x00\x10JFIF") == "image/jpeg"
    assert sniff_mime_type(b"Statement ref RRN-123456\n") == "text/plain"

    for dangerous in (
        b"<svg onload=alert(1)>",
        b"<html><body><script>alert(1)</script></body></html>",
        b"MZ\x90\x00\x03\x00\x00\x00",
        b"\x7fELF\x02\x01\x01\x00",
        b"PK\x03\x04fake-office-macro",
        b"#!/bin/sh\nwhoami\n",
    ):
        with pytest.raises(Exception, match=r"permitted|rejected"):
            sniff_mime_type(dangerous)

    with pytest.raises(Exception, match="extension"):
        validate_evidence_upload(
            filename="fake.png",
            declared_content_type="image/png",
            payload=b"%PDF-1.7\nevil",
        )


def test_quarantine_fail_closed_when_scanner_unavailable_and_maker_checker_release(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Make "no scanner available" deterministic even on hosts with a ClamAV CLI installed,
    # so the fail-closed quarantine path is always exercised (never skipped by a branch).
    monkeypatch.setattr(local_evidence.shutil, "which", lambda _name: None)
    client, case_a, analyst_a, admin_a, dual_user_a, _analyst_b, now, iss = _build_evidence_app(
        tmp_path,
        scanner=FailClosedMalwareScanner(allow_signature_only_when_no_clam=False),
    )
    analyst_hdrs = {
        "Authorization": f"Bearer {make_jwt_for_user(analyst_a, now, iss)}",
        "X-Prahari-Tenant": "PRBA",
    }
    admin_hdrs = {
        "Authorization": f"Bearer {make_jwt_for_user(admin_a, now, iss)}",
        "X-Prahari-Tenant": "PRBA",
    }
    dual_hdrs = {
        "Authorization": f"Bearer {make_jwt_for_user(dual_user_a, now, iss)}",
        "X-Prahari-Tenant": "PRBA",
    }

    traversal_upload = client.post(
        f"/v1/cases/{case_a}/evidence",
        headers=analyst_hdrs,
        files={"file": ("../../receipt.pdf", b"%PDF-1.7\n%receipt body\n", "application/pdf")},
    )
    assert traversal_upload.status_code == 422

    upload = client.post(
        f"/v1/cases/{case_a}/evidence",
        headers=analyst_hdrs,
        files={"file": ("receipt (1).pdf", b"%PDF-1.7\n%receipt body\n", "application/pdf")},
    )
    assert upload.status_code == 201, upload.text
    file_data = upload.json()
    file_id = file_data["id"]
    assert file_data["filename"] == "receipt_1_.pdf"

    assert file_data["quarantine_status"] == "QUARANTINED"
    denied = client.get(f"/v1/evidence/{file_id}/download", headers=analyst_hdrs)
    assert denied.status_code == 409

    dual_upload = client.post(
        f"/v1/cases/{case_a}/evidence",
        headers=dual_hdrs,
        files={"file": ("dual_note.txt", b"Uploaded by dual-role user\n", "text/plain")},
    )
    assert dual_upload.status_code == 201
    dual_file_id = dual_upload.json()["id"]
    self_approve = client.post(
        f"/v1/admin/evidence/{dual_file_id}:scan-result",
        headers=dual_hdrs,
        json={"approved": True, "reason": "Self-approve attempt"},
    )
    assert self_approve.status_code == 403

    approve = client.post(
        f"/v1/admin/evidence/{file_id}:scan-result",
        headers=admin_hdrs,
        json={"approved": True, "reason": "Verified clean out-of-band"},
    )
    assert approve.status_code == 200
    assert approve.json()["quarantine_status"] == "APPROVED"

    dl = client.get(f"/v1/evidence/{file_id}/download", headers=analyst_hdrs)
    assert dl.status_code == 200
    assert dl.headers["x-content-type-options"] == "nosniff"
    assert 'attachment; filename="receipt_1_.pdf"' in dl.headers["content-disposition"]
    assert dl.content.startswith(b"%PDF-1.7")

    again = client.post(
        f"/v1/admin/evidence/{file_id}:scan-result",
        headers=admin_hdrs,
        json={"approved": True, "reason": "Second approval"},
    )
    assert again.status_code == 409

    # Rejecting an already-approved file must remove the *approved* blob, not the (empty)
    # quarantine slot, so the payload is really gone and can no longer be served.
    approved_blob = tmp_path / "approved"
    assert any(approved_blob.rglob(f"{file_id}.bin"))
    revoke = client.post(
        f"/v1/admin/evidence/{file_id}:scan-result",
        headers=admin_hdrs,
        json={"approved": False, "reason": "Found malicious on re-review"},
    )
    assert revoke.status_code == 200
    assert revoke.json()["quarantine_status"] == "REJECTED"
    assert not any(approved_blob.rglob(f"{file_id}.bin"))
    assert client.get(f"/v1/evidence/{file_id}/download", headers=analyst_hdrs).status_code == 409
    re_reject = client.post(
        f"/v1/admin/evidence/{file_id}:scan-result",
        headers=admin_hdrs,
        json={"approved": False, "reason": "again"},
    )
    assert re_reject.status_code == 409


def test_eicar_rejection_and_cross_tenant_evidence_isolation(tmp_path: Path) -> None:
    client, case_a, analyst_a, _admin_a, _dual_user_a, analyst_b, now, iss = _build_evidence_app(
        tmp_path,
        scanner=CleanStubScanner(),
    )
    hdrs_a = {
        "Authorization": f"Bearer {make_jwt_for_user(analyst_a, now, iss)}",
        "X-Prahari-Tenant": "PRBA",
    }
    hdrs_b = {
        "Authorization": f"Bearer {make_jwt_for_user(analyst_b, now, iss)}",
        "X-Prahari-Tenant": "PRBB",
    }

    infected = client.post(
        f"/v1/cases/{case_a}/evidence",
        headers=hdrs_a,
        files={"file": ("eicar.txt", EICAR_TEST_SIGNATURE, "text/plain")},
    )
    assert infected.status_code == 201
    assert infected.json()["quarantine_status"] == "REJECTED"
    infected_id = infected.json()["id"]
    assert client.get(f"/v1/evidence/{infected_id}/download", headers=hdrs_a).status_code == 409

    clean = client.post(
        f"/v1/cases/{case_a}/evidence",
        headers=hdrs_a,
        files={"file": ("call_log.txt", b"Verified call transcript line 1\n", "text/plain")},
    )
    assert clean.status_code == 201
    assert clean.json()["quarantine_status"] == "APPROVED"
    clean_id = clean.json()["id"]

    assert client.get(f"/v1/cases/{case_a}/evidence", headers=hdrs_b).status_code == 404
    assert (
        client.post(
            f"/v1/cases/{case_a}/evidence",
            headers=hdrs_b,
            files={"file": ("cross.txt", b"cross-tenant", "text/plain")},
        ).status_code
        == 404
    )
    assert client.get(f"/v1/evidence/{clean_id}/download", headers=hdrs_b).status_code == 404


async def _start_loopback_clamd(
    mode: dict[str, str],
    received_payloads: list[bytes],
) -> tuple[asyncio.AbstractServer, int]:
    async def _handle_clamd(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            cmd = await reader.readuntil(b"\x00")
            if cmd == b"zPING\x00":
                writer.write(b"PONG\x00")
            elif cmd == b"zVERSION\x00":
                writer.write(b"ClamAV 1.4.2/test\x00")
            elif cmd == b"zINSTREAM\x00":
                buf = bytearray()
                while True:
                    (chunk_len,) = struct.unpack("!I", await reader.readexactly(4))
                    if chunk_len == 0:
                        break
                    buf.extend(await reader.readexactly(chunk_len))
                received_payloads.append(bytes(buf))
                b = mode["behavior"]
                if b == "stall":
                    await asyncio.sleep(0.5)
                    return
                reply = (
                    b"stream: OK\x00"
                    if b == "clean"
                    else b"stream: Win.Test.Custom FOUND\x00"
                    if b == "infected"
                    else b"stream: INTERNAL_ERROR\x00"
                )
                writer.write(reply)
            await writer.drain()
        finally:
            writer.close()
            with contextlib.suppress(OSError):
                await writer.wait_closed()

    server = await asyncio.start_server(_handle_clamd, "127.0.0.1", 0)
    return server, int(server.sockets[0].getsockname()[1])


async def test_clamd_instream_protocol_clean_infected_timeout_and_fail_closed() -> None:
    """Exercise real TCP zPING/zVERSION/zINSTREAM wire protocol against a local clamd socket server."""
    received_payloads: list[bytes] = []
    mode = {"behavior": "clean"}
    server, port = await _start_loopback_clamd(mode, received_payloads)
    scanner = FailClosedMalwareScanner(clamd_host="127.0.0.1", clamd_port=port, timeout_seconds=0.25)
    try:
        assert await scanner.ping() is True
        assert await scanner.version() == "ClamAV 1.4.2/test"
        res_clean = await scanner.scan_bytes(
            filename="stmt.txt",
            mime_type="text/plain",
            payload=b"Bank statement line\n" * 600,
        )
        assert (res_clean.available, res_clean.clean, res_clean.verdict) == (True, True, "CLEAN")
        assert received_payloads[-1] == b"Bank statement line\n" * 600

        mode["behavior"] = "infected"
        res_inf = await scanner.scan_bytes(filename="bad.txt", mime_type="text/plain", payload=b"bad payload")
        assert (res_inf.available, res_inf.clean, res_inf.verdict) == (True, False, "INFECTED")

        mode["behavior"] = "error"
        res_err = await scanner.scan_bytes(filename="err.txt", mime_type="text/plain", payload=b"abc")
        assert (res_err.available, res_err.clean, res_err.verdict) == (False, False, "SCAN_ERROR")

        mode["behavior"] = "stall"
        res_timeout = await scanner.scan_bytes(filename="slow.txt", mime_type="text/plain", payload=b"abc")
        assert (res_timeout.available, res_timeout.clean, res_timeout.verdict) == (
            False,
            False,
            "SCAN_TIMEOUT",
        )
    finally:
        server.close()
        await server.wait_closed()

    res_down = await scanner.scan_bytes(filename="down.txt", mime_type="text/plain", payload=b"abc")
    assert res_down.available is False
    assert res_down.clean is False
    assert res_down.verdict in {"SCAN_UNAVAILABLE", "SCAN_TIMEOUT"}


def test_rejected_evidence_cannot_be_promoted_and_scanner_exception_fails_closed(tmp_path: Path) -> None:
    """Verify REJECTED evidence refuses manual promotion (409) and scanner exceptions quarantine."""
    client, case_a, analyst_a, admin_a, _dual, _b, now, iss = _build_evidence_app(
        tmp_path,
        scanner=CleanStubScanner(),
    )
    hdrs_analyst = {
        "Authorization": f"Bearer {make_jwt_for_user(analyst_a, now, iss)}",
        "X-Prahari-Tenant": "PRBA",
    }
    hdrs_admin = {
        "Authorization": f"Bearer {make_jwt_for_user(admin_a, now, iss)}",
        "X-Prahari-Tenant": "PRBA",
    }
    inf = client.post(
        f"/v1/cases/{case_a}/evidence",
        headers=hdrs_analyst,
        files={"file": ("eicar.txt", EICAR_TEST_SIGNATURE, "text/plain")},
    )
    assert inf.status_code == 201
    fid = inf.json()["id"]
    promote_rejected = client.post(
        f"/v1/admin/evidence/{fid}:scan-result",
        headers=hdrs_admin,
        json={"approved": True, "reason": "Try override malware rejection"},
    )
    assert promote_rejected.status_code == 409

    class ExplodingScanner(MalwareScannerPort):
        async def scan_bytes(self, *, filename: str, mime_type: str, payload: bytes) -> MalwareScanResult:
            del filename, mime_type, payload
            raise RuntimeError("clamd crashed")

    client_err, case_err, analyst_err, *_rest, now_e, iss_e = _build_evidence_app(
        tmp_path / "err",
        scanner=ExplodingScanner(),
    )
    res_exc = client_err.post(
        f"/v1/cases/{case_err}/evidence",
        headers={
            "Authorization": f"Bearer {make_jwt_for_user(analyst_err, now_e, iss_e)}",
            "X-Prahari-Tenant": "PRBA",
        },
        files={"file": ("note.txt", b"normal evidence content\n", "text/plain")},
    )
    assert res_exc.status_code == 201
    assert res_exc.json()["quarantine_status"] == "QUARANTINED"
    assert res_exc.json()["scan_verdict"] == "SCAN_ERROR"


async def test_promotion_is_idempotent_after_a_lost_metadata_update(tmp_path: Path) -> None:
    """A retried approval after the blob moved but the DB update failed must not 404."""
    store = LocalQuarantinedEvidenceStore(tmp_path)
    tid, fid = new_id(), new_id()
    await store.put_quarantined(tenant_id=tid, file_id=fid, payload=b"%PDF-1.7\n")
    first = await store.promote_to_approved(tenant_id=tid, file_id=fid)
    assert await store.promote_to_approved(tenant_id=tid, file_id=fid) == first
    assert await store.read_approved(tenant_id=tid, file_id=fid) == b"%PDF-1.7\n"
    await store.delete_approved(tenant_id=tid, file_id=fid)
    with pytest.raises(NotFoundError):
        await store.read_approved(tenant_id=tid, file_id=fid)
    with pytest.raises(NotFoundError):
        await store.promote_to_approved(tenant_id=tid, file_id=fid)
