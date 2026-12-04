"""HMAC-signed keyset pagination cursors per Section S9.19."""

from __future__ import annotations

import base64
import binascii
import hmac
import json
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from prahari.core.crypto import constant_time_eq
from prahari.core.errors import ValidationError
from prahari.core.timeutil import ensure_utc

DEFAULT_PAGE_LIMIT = 50
MAX_PAGE_LIMIT = 200


@dataclass(frozen=True)
class Page[T]:
    """Keyset-paginated response slice."""

    items: list[T]
    next_cursor: str | None
    has_more: bool


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(token: str) -> bytes:
    pad = "=" * (-len(token) % 4)
    return base64.urlsafe_b64decode(token + pad)


def encode_cursor(created_at: datetime, row_id: UUID, signing_key: bytes) -> str:
    """Encode and HMAC-sign a (created_at, id) keyset cursor."""
    ts = ensure_utc(created_at).isoformat()
    payload = json.dumps({"t": ts, "id": str(row_id)}, separators=(",", ":"), sort_keys=True).encode("utf-8")
    sig = hmac.new(signing_key, payload, "sha256").digest()
    return f"{_b64url_encode(payload)}.{_b64url_encode(sig)}"


def decode_cursor(cursor: str, signing_key: bytes) -> tuple[datetime, UUID]:
    """Verify HMAC signature and decode a keyset cursor, raising ValidationError if invalid."""
    if "." not in cursor:
        msg = "Invalid pagination cursor format"
        raise ValidationError(msg)
    payload_b64, sig_b64 = cursor.split(".", 1)
    try:
        payload_bytes = _b64url_decode(payload_b64)
        sig_bytes = _b64url_decode(sig_b64)
    except (binascii.Error, ValueError) as exc:
        msg = "Invalid pagination cursor encoding"
        raise ValidationError(msg) from exc

    expected_sig = hmac.new(signing_key, payload_bytes, "sha256").digest()
    if not constant_time_eq(sig_bytes, expected_sig):
        msg = "Invalid pagination cursor signature"
        raise ValidationError(msg)

    try:
        data = json.loads(payload_bytes.decode("utf-8"))
        created_at = ensure_utc(datetime.fromisoformat(data["t"]))
        row_id = UUID(data["id"])
    except (KeyError, TypeError, ValueError) as exc:
        msg = "Malformed pagination cursor payload"
        raise ValidationError(msg) from exc

    return created_at, row_id
