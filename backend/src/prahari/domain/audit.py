"""Pure tamper-evident SHA-256 hash chain computation and verification (S9.13)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final
from uuid import UUID

GENESIS_PREV_HASH: Final[bytes] = b"\x00" * 32


@dataclass(frozen=True, slots=True)
class AuditBody:
    """Canonical payload fields hashed into every audit_log row."""

    tenant_id: UUID | None
    seq: int
    occurred_at: datetime
    actor_type: str
    actor_id: str
    action: str
    entity_type: str
    entity_id: str
    request_id: str | None
    payload: dict[str, Any]

    def to_canonical_dict(self) -> dict[str, Any]:
        """Serialize without nondeterministic whitespace or key ordering."""
        return {
            "tenant_id": str(self.tenant_id) if self.tenant_id is not None else None,
            "seq": self.seq,
            "occurred_at": self.occurred_at.isoformat(),
            "actor_type": self.actor_type,
            "actor_id": self.actor_id,
            "action": self.action,
            "entity_type": self.entity_type,
            "entity_id": self.entity_id,
            "request_id": self.request_id,
            "payload": self.payload,
        }


@dataclass(frozen=True, slots=True)
class AuditChainRow:
    """Stored audit row used during offline or API chain verification."""

    seq: int
    occurred_at: datetime
    tenant_id: UUID | None
    actor_type: str
    actor_id: str
    action: str
    entity_type: str
    entity_id: str
    request_id: str | None
    payload: dict[str, Any]
    prev_hash: bytes
    hash: bytes


@dataclass(frozen=True, slots=True)
class VerifyAuditResult:
    """Result of verifying an entire tenant or platform audit chain."""

    ok: bool
    checked_count: int
    broken_at_seq: int | None = None
    reason: str | None = None
    # Set when the verified window ended before the chain did; resume from this seq.
    next_from_seq: int | None = None


def compute_audit_hash(prev_hash: bytes, body: AuditBody) -> bytes:
    """Compute `sha256(prev_hash + canonical_json(body)).digest()` (S9.13)."""
    canonical = json.dumps(
        body.to_canonical_dict(),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")
    return hashlib.sha256(prev_hash + canonical).digest()


def verify_audit_chain(
    rows: Sequence[AuditChainRow],
    *,
    start_seq: int = 1,
    start_prev_hash: bytes = GENESIS_PREV_HASH,
) -> VerifyAuditResult:
    """Walk ordered audit rows and detect any broken prev_hash, sequence gap, or modified row.

    A window starting after seq 1 is anchored on ``start_prev_hash``, the stored hash of
    entry ``start_seq - 1``, so long chains can be verified in bounded slices.
    """
    expected_prev = start_prev_hash
    expected_seq = start_seq
    for row in rows:
        if row.seq != expected_seq:
            return VerifyAuditResult(
                ok=False,
                checked_count=expected_seq - start_seq,
                broken_at_seq=row.seq,
                reason=f"expected seq {expected_seq}, found {row.seq}",
            )
        if row.prev_hash != expected_prev:
            return VerifyAuditResult(
                ok=False,
                checked_count=expected_seq - start_seq,
                broken_at_seq=row.seq,
                reason="prev_hash mismatch",
            )
        body = AuditBody(
            tenant_id=row.tenant_id,
            seq=row.seq,
            occurred_at=row.occurred_at,
            actor_type=row.actor_type,
            actor_id=row.actor_id,
            action=row.action,
            entity_type=row.entity_type,
            entity_id=row.entity_id,
            request_id=row.request_id,
            payload=row.payload,
        )
        expected_hash = compute_audit_hash(expected_prev, body)
        if row.hash != expected_hash:
            return VerifyAuditResult(
                ok=False,
                checked_count=expected_seq - start_seq,
                broken_at_seq=row.seq,
                reason="entry hash mismatch",
            )
        expected_prev = row.hash
        expected_seq += 1

    return VerifyAuditResult(ok=True, checked_count=len(rows), broken_at_seq=None, reason=None)
