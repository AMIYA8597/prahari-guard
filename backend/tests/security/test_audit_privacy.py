"""Milestone 6 security tests: PII/token log redaction, security metrics, audit hash-chain, crypto AAD."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from prahari.core.crypto import AesGcmKeyring, CryptoTamperError
from prahari.core.logging import emit_security_event, redact_pii_processor, redact_text
from prahari.core.metrics import SECURITY_EVENTS_TOTAL
from prahari.domain.audit import (
    GENESIS_PREV_HASH,
    AuditBody,
    AuditChainRow,
    compute_audit_hash,
    verify_audit_chain,
)


def test_logging_redacts_secrets_tokens_and_indian_pii() -> None:
    sample_jwt = ".".join(
        [
            "eyJhbGciOiJIUzI1NiJ9",
            "eyJzdWIiOiIxMjM0NTYifQ",
            "sig_secret_value_abc",  # pragma: allowlist secret
        ]
    )
    sample_key = "prk_live_abc12345_SecretKeyPayload999888777666"  # pragma: allowlist secret
    msg = (
        f"Bearer {sample_jwt} failed with key={sample_key} for user asha@example.in "
        "vpa asha.r@okaxis mobile +91-9876543210 PAN ABCDE1234F acct 123456789012"
    )
    redacted = redact_text(msg)
    assert sample_jwt not in redacted
    assert sample_key not in redacted
    assert "asha@example.in" not in redacted
    assert "asha.r@okaxis" not in redacted
    assert "9876543210" not in redacted
    assert "ABCDE1234F" not in redacted  # pragma: allowlist secret
    assert "123456789012" not in redacted

    record = redact_pii_processor(
        None,
        "warning",
        {
            "event": "auth_failed",
            "access_token": "tok_secret",
            "refresh_token": "rt_secret",
            "aadhaar": "123456789012",
            "detail": f"Authorization Bearer {sample_jwt}",
        },
    )
    expected_mask = "[REDACTED]"
    assert record["access_token"] == expected_mask
    assert record["refresh_token"] == expected_mask
    assert record["aadhaar"] == expected_mask
    assert sample_jwt not in record["detail"]


def test_security_event_metric_and_audit_chain_tamper_detection() -> None:
    before = SECURITY_EVENTS_TOTAL.labels(event="auth_denied_test", outcome="denied")._value.get()
    emit_security_event("auth_denied_test", outcome="denied", tenant_code="PRBA")
    after = SECURITY_EVENTS_TOTAL.labels(event="auth_denied_test", outcome="denied")._value.get()
    assert after == before + 1.0

    t_id = uuid4()
    now = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
    b1 = AuditBody(t_id, 1, now, "USER", "u1", "hold.approved", "hold", "h1", "req-1", {"amount": 5000})
    h1 = compute_audit_hash(GENESIS_PREV_HASH, b1)
    b2 = AuditBody(t_id, 2, now, "USER", "u2", "evidence.uploaded", "evidence", "e1", "req-2", {"ok": True})
    h2 = compute_audit_hash(h1, b2)

    valid_rows = [
        AuditChainRow(
            1,
            now,
            t_id,
            "USER",
            "u1",
            "hold.approved",
            "hold",
            "h1",
            "req-1",
            {"amount": 5000},
            GENESIS_PREV_HASH,
            h1,
        ),
        AuditChainRow(
            2, now, t_id, "USER", "u2", "evidence.uploaded", "evidence", "e1", "req-2", {"ok": True}, h1, h2
        ),
    ]
    assert verify_audit_chain(valid_rows).ok is True

    # Mutating row 1 payload breaks audit hash chain verification at seq 1
    tampered_rows = [
        AuditChainRow(
            1,
            now,
            t_id,
            "USER",
            "u1",
            "hold.approved",
            "hold",
            "h1",
            "req-1",
            {"amount": 9999},
            GENESIS_PREV_HASH,
            h1,
        ),
        valid_rows[1],
    ]
    res = verify_audit_chain(tampered_rows)
    assert res.ok is False
    assert res.broken_at_seq == 1


def test_aes_gcm_aad_prevents_cross_tenant_ciphertext_transplantation() -> None:
    cipher = AesGcmKeyring({"k1": b"\x01" * 32}, active_kid="k1")
    ct = cipher.encrypt("9876543210", aad=b"tenant-a")
    assert cipher.decrypt_text(ct, aad=b"tenant-a") == "9876543210"
    with pytest.raises(CryptoTamperError):
        cipher.decrypt_text(ct, aad=b"tenant-b")
