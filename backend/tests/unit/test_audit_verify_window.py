"""Audit verification in bounded, resumable windows (P2 item 18)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from prahari.domain.audit import (
    GENESIS_PREV_HASH,
    AuditBody,
    AuditChainRow,
    compute_audit_hash,
    verify_audit_chain,
)

T0 = datetime(2026, 12, 12, 0, 0, tzinfo=UTC)


def _chain(n: int) -> list[AuditChainRow]:
    rows: list[AuditChainRow] = []
    prev = GENESIS_PREV_HASH
    for seq in range(1, n + 1):
        body = AuditBody(
            tenant_id=None,
            seq=seq,
            occurred_at=T0 + timedelta(seconds=seq),
            actor_type="SYSTEM",
            actor_id="t",
            action="x",
            entity_type="E",
            entity_id=str(seq),
            request_id=None,
            payload={"i": seq},
        )
        h = compute_audit_hash(prev, body)
        rows.append(
            AuditChainRow(
                seq=seq,
                occurred_at=body.occurred_at,
                tenant_id=None,
                actor_type="SYSTEM",
                actor_id="t",
                action="x",
                entity_type="E",
                entity_id=str(seq),
                request_id=None,
                payload={"i": seq},
                prev_hash=prev,
                hash=h,
            )
        )
        prev = h
    return rows


def test_windows_anchor_on_previous_hash_and_detect_tampering() -> None:
    rows = _chain(10)
    assert verify_audit_chain(rows).checked_count == 10
    second = verify_audit_chain(rows[4:8], start_seq=5, start_prev_hash=rows[3].hash)
    assert second.ok
    assert second.checked_count == 4
    # A wrong anchor (e.g. a forged predecessor) is detected at the first row of the window.
    forged = verify_audit_chain(rows[4:8], start_seq=5, start_prev_hash=b"\x01" * 32)
    assert not forged.ok
    assert forged.broken_at_seq == 5
