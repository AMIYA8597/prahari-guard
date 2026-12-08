"""Live ClamAV clamd integration tests (zPING, zVERSION, zINSTREAM clean & EICAR)."""

from __future__ import annotations

import os

import pytest

from prahari.adapters.storage.local_evidence import (
    EICAR_TEST_SIGNATURE,
    FailClosedMalwareScanner,
)

pytestmark = pytest.mark.clamav


def _resolve_clamd_target() -> tuple[str | None, int, str | None]:
    host = os.environ.get("CLAMD_HOST")
    port = int(os.environ.get("CLAMD_PORT", "3310"))
    sock = os.environ.get("CLAMD_SOCKET")
    if not host and not sock:
        if os.environ.get("PRAHARI_REQUIRE_LIVE_CLAMAV") == "1":
            pytest.fail("PRAHARI_REQUIRE_LIVE_CLAMAV=1 but neither CLAMD_HOST nor CLAMD_SOCKET is set")
        pytest.skip("CLAMD_HOST or CLAMD_SOCKET required for live ClamAV integration test")
    return host, port, sock


async def test_live_clamd_ping_version_clean_and_eicar() -> None:
    """Exercise zPING, zVERSION, and zINSTREAM against a live clamd daemon."""
    host, port, sock = _resolve_clamd_target()
    scanner = FailClosedMalwareScanner(
        clamd_host=host,
        clamd_port=port,
        clamd_socket=sock,
        timeout_seconds=10.0,
    )
    assert await scanner.ping() is True
    ver = await scanner.version()
    assert ver is not None
    assert "ClamAV" in ver

    clean_pdf = await scanner.scan_bytes(
        filename="statement.pdf",
        mime_type="application/pdf",
        payload=b"%PDF-1.7\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\n",
    )
    assert clean_pdf.available is True
    assert clean_pdf.clean is True
    assert clean_pdf.verdict == "CLEAN"

    # Exercise zINSTREAM directly via _scan_via_clamd on EICAR so clamd itself detects it
    eicar_res = await scanner._scan_via_clamd(EICAR_TEST_SIGNATURE)
    assert eicar_res.available is True
    assert eicar_res.clean is False
    assert eicar_res.verdict == "INFECTED"
