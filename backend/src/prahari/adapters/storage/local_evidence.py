"""Quarantined local evidence blob storage and fail-closed ClamAV/clamd malware scanner."""

from __future__ import annotations

import asyncio
import contextlib
import shutil
import struct
from pathlib import Path
from uuid import UUID

from prahari.core.errors import NotFoundError, ValidationError
from prahari.ports.evidence import EvidenceBlobStorePort, MalwareScannerPort, MalwareScanResult

EICAR_TEST_SIGNATURE = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"
_INSTREAM_CHUNK_BYTES = 8192


class LocalQuarantinedEvidenceStore(EvidenceBlobStorePort):
    """Stores uploads in an isolated quarantine directory before promoting approved blobs."""

    def __init__(self, root_dir: Path) -> None:
        self._root = root_dir.resolve()
        self._quarantine_dir = (self._root / "quarantine").resolve()
        self._approved_dir = (self._root / "approved").resolve()
        self._quarantine_dir.mkdir(parents=True, exist_ok=True)
        self._approved_dir.mkdir(parents=True, exist_ok=True)

    def _resolve_key(self, base: Path, tenant_id: UUID, file_id: UUID) -> Path:
        target = (base / str(tenant_id) / f"{file_id}.bin").resolve()
        if not target.is_relative_to(base):
            msg = "Invalid evidence storage path"
            raise ValidationError(msg)
        return target

    async def put_quarantined(self, *, tenant_id: UUID, file_id: UUID, payload: bytes) -> str:
        path = self._resolve_key(self._quarantine_dir, tenant_id, file_id)
        await asyncio.to_thread(self._write_bytes, path, payload)
        return f"quarantine/{tenant_id}/{file_id}.bin"

    async def promote_to_approved(self, *, tenant_id: UUID, file_id: UUID) -> str:
        src = self._resolve_key(self._quarantine_dir, tenant_id, file_id)
        dst = self._resolve_key(self._approved_dir, tenant_id, file_id)
        await asyncio.to_thread(self._move_file, src, dst)
        return f"approved/{tenant_id}/{file_id}.bin"

    async def read_approved(self, *, tenant_id: UUID, file_id: UUID) -> bytes:
        path = self._resolve_key(self._approved_dir, tenant_id, file_id)
        if not path.exists():
            msg = "Approved evidence payload not found"
            raise NotFoundError(msg)
        return await asyncio.to_thread(path.read_bytes)

    async def delete_quarantined(self, *, tenant_id: UUID, file_id: UUID) -> None:
        path = self._resolve_key(self._quarantine_dir, tenant_id, file_id)
        await asyncio.to_thread(self._unlink_if_exists, path)

    async def delete_approved(self, *, tenant_id: UUID, file_id: UUID) -> None:
        path = self._resolve_key(self._approved_dir, tenant_id, file_id)
        await asyncio.to_thread(self._unlink_if_exists, path)

    @staticmethod
    def _write_bytes(path: Path, payload: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)

    @staticmethod
    def _move_file(src: Path, dst: Path) -> None:
        if not src.exists():
            if dst.exists():
                return  # already promoted by an earlier attempt whose DB update did not commit
            msg = "Quarantined evidence blob missing"
            raise NotFoundError(msg)
        dst.parent.mkdir(parents=True, exist_ok=True)
        src.replace(dst)

    @staticmethod
    def _unlink_if_exists(path: Path) -> None:
        if path.exists():
            path.unlink()


class FailClosedMalwareScanner(MalwareScannerPort):
    """Fail-closed malware scanner supporting EICAR, networked clamd INSTREAM, and local CLI."""

    def __init__(
        self,
        *,
        clamd_host: str | None = None,
        clamd_port: int = 3310,
        clamd_socket: str | None = None,
        timeout_seconds: float = 15.0,
        allow_signature_only_when_no_clam: bool = False,
    ) -> None:
        self._clamd_host = clamd_host.strip() if clamd_host and clamd_host.strip() else None
        self._clamd_port = clamd_port
        self._clamd_socket = clamd_socket.strip() if clamd_socket and clamd_socket.strip() else None
        self._timeout_seconds = timeout_seconds
        self._allow_fallback = allow_signature_only_when_no_clam

    @property
    def clamd_configured(self) -> bool:
        return self._clamd_socket is not None or self._clamd_host is not None

    async def _open_clamd(self) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        if self._clamd_socket is not None:
            open_unix = getattr(asyncio, "open_unix_connection", None)
            if open_unix is None:
                msg = "Unix domain sockets are unavailable on this platform"
                raise OSError(msg)
            reader, writer = await open_unix(self._clamd_socket)
            return reader, writer
        if self._clamd_host is not None:
            return await asyncio.open_connection(self._clamd_host, self._clamd_port)
        msg = "clamd host/socket is not configured"
        raise OSError(msg)

    async def _send_clamd_command(self, cmd: bytes, payload: bytes | None = None) -> str:
        async def _exchange() -> str:
            reader, writer = await self._open_clamd()
            try:
                writer.write(cmd)
                if payload is not None:
                    for offset in range(0, len(payload), _INSTREAM_CHUNK_BYTES):
                        chunk = payload[offset : offset + _INSTREAM_CHUNK_BYTES]
                        writer.write(struct.pack("!I", len(chunk)) + chunk)
                    writer.write(struct.pack("!I", 0))
                await writer.drain()
                raw = await reader.readuntil(b"\x00")
                return raw.rstrip(b"\x00\r\n").decode("utf-8", errors="replace").strip()
            finally:
                writer.close()
                with contextlib.suppress(OSError):
                    await writer.wait_closed()

        return await asyncio.wait_for(_exchange(), timeout=self._timeout_seconds)

    async def ping(self) -> bool:
        """Verify live clamd daemon reachability (`zPING` -> `PONG`)."""
        if not self.clamd_configured:
            return False
        try:
            reply = await self._send_clamd_command(b"zPING\x00")
        except (TimeoutError, OSError, asyncio.IncompleteReadError):
            return False
        return reply == "PONG"

    async def version(self) -> str | None:
        """Return clamd engine version string (`zVERSION`) when reachable."""
        if not self.clamd_configured:
            return None
        try:
            reply = await self._send_clamd_command(b"zVERSION\x00")
        except (TimeoutError, OSError, asyncio.IncompleteReadError):
            return None
        return reply or None

    async def _scan_via_clamd(self, payload: bytes) -> MalwareScanResult:
        try:
            reply = await self._send_clamd_command(b"zINSTREAM\x00", payload)
        except TimeoutError:
            return MalwareScanResult(
                available=False,
                clean=False,
                engine="clamd",
                verdict="SCAN_TIMEOUT",
                detail="clamd scan timed out; file held in QUARANTINED state",
            )
        except (OSError, asyncio.IncompleteReadError):
            return MalwareScanResult(
                available=False,
                clean=False,
                engine="clamd",
                verdict="SCAN_UNAVAILABLE",
                detail="clamd daemon unavailable; file held in QUARANTINED state (fail-closed)",
            )

        if reply == "stream: OK":
            return MalwareScanResult(
                available=True,
                clean=True,
                engine="clamd",
                verdict="CLEAN",
                detail="clamd INSTREAM returned stream: OK",
            )
        if reply.endswith("FOUND"):
            return MalwareScanResult(
                available=True,
                clean=False,
                engine="clamd",
                verdict="INFECTED",
                detail=reply[:200],
            )
        return MalwareScanResult(
            available=False,
            clean=False,
            engine="clamd",
            verdict="SCAN_ERROR",
            detail=(reply[:200] or "Unexpected clamd INSTREAM response"),
        )

    async def _scan_via_cli(self, clamscan_bin: str, payload: bytes) -> MalwareScanResult:
        proc = await asyncio.create_subprocess_exec(
            clamscan_bin,
            "--no-summary",
            "-",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(payload),
                timeout=self._timeout_seconds,
            )
        except TimeoutError:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            with contextlib.suppress(ProcessLookupError, TimeoutError):
                await asyncio.wait_for(proc.wait(), timeout=2.0)
            return MalwareScanResult(
                available=False,
                clean=False,
                engine="clamav",
                verdict="SCAN_TIMEOUT",
                detail="ClamAV CLI scan timed out; file held in QUARANTINED state",
            )

        out_text = (stdout or stderr).decode("utf-8", errors="replace").strip()
        if proc.returncode == 0:
            return MalwareScanResult(
                available=True,
                clean=True,
                engine="clamav",
                verdict="CLEAN",
                detail="ClamAV scan returned 0",
            )
        if proc.returncode == 1:
            return MalwareScanResult(
                available=True,
                clean=False,
                engine="clamav",
                verdict="INFECTED",
                detail=out_text[:200] or "ClamAV detected malware",
            )
        return MalwareScanResult(
            available=False,
            clean=False,
            engine="clamav",
            verdict="SCAN_ERROR",
            detail=out_text[:200] or f"ClamAV exited with code {proc.returncode}",
        )

    async def scan_bytes(
        self,
        *,
        filename: str,  # noqa: ARG002 - signature conforms to MalwareScannerPort
        mime_type: str,  # noqa: ARG002 - signature conforms to MalwareScannerPort
        payload: bytes,
    ) -> MalwareScanResult:
        if EICAR_TEST_SIGNATURE in payload:
            return MalwareScanResult(
                available=True,
                clean=False,
                engine="prahari-eicar",
                verdict="INFECTED",
                detail="EICAR standard malware signature detected",
            )

        if self.clamd_configured:
            return await self._scan_via_clamd(payload)

        clamscan_bin = shutil.which("clamscan") or shutil.which("clamdscan")
        if clamscan_bin is not None:
            return await self._scan_via_cli(clamscan_bin, payload)

        if self._allow_fallback:
            return MalwareScanResult(
                available=True,
                clean=True,
                engine="prahari-signature-fallback",
                verdict="CLEAN_SIGNATURE_ONLY",
                detail="ClamAV binary absent; permitted only in explicit non-strict dev test mode",
            )

        return MalwareScanResult(
            available=False,
            clean=False,
            engine="clamav",
            verdict="SCAN_UNAVAILABLE",
            detail="Malware scanner unavailable; file held in QUARANTINED state (fail-closed)",
        )
