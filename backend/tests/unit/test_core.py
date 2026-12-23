"""Unit tests T-CORE-01..04, T-CORE-06, clock, timeutil, pagination, and settings."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from io import StringIO
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

import pytest
from pydantic import SecretStr

from prahari.adapters.db import uow
from prahari.core import clock, crypto, ids, logging, money, pagination, timeutil
from prahari.domain.enums import IdentifierType
from tests.conftest import make_test_settings


def test_t_core_01_money_formatting_and_allocation() -> None:
    """T-CORE-01: money formatting and arithmetic never use floats."""
    assert money.as_paise(0) == 0
    assert money.as_paise(12345, allow_zero=False) == 12345
    assert money.rupees_to_paise("1,23,456.78") == 12345678
    assert money.rupees_to_paise("₹500") == 50000
    assert money.rupees_to_paise("100.5") == 10050
    assert money.format_inr(0) == "₹0.00"
    assert money.format_inr(99900) == "₹999.00"
    assert money.format_inr(12345678) == "₹1,23,456.78"
    assert money.format_inr(1000000000) == "₹1,00,00,000.00"
    assert money.format_inr(-505) == "-₹5.05"

    with pytest.raises(TypeError):
        money.as_paise(10.5)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        money.as_paise(True)
    with pytest.raises(ValueError, match="out of range"):
        money.as_paise(-1)
    with pytest.raises(ValueError, match="out of range"):
        money.as_paise(0, allow_zero=False)
    with pytest.raises(ValueError, match="Invalid INR"):
        money.rupees_to_paise("12.345")
    with pytest.raises(TypeError):
        money.format_inr(12.34)  # type: ignore[arg-type]

    # Largest remainder preserves total and breaks ties by older index
    assert money.largest_remainder_allocate(100, [1, 1, 1]) == [34, 33, 33]
    assert money.largest_remainder_allocate(0, []) == []
    with pytest.raises(ValueError, match="empty weights"):
        money.largest_remainder_allocate(10, [])


def test_t_core_02_uuidv7_monotonic() -> None:
    """T-CORE-02: UUIDv7 generation is version 7 and monotonic across calls."""
    generated = [ids.new_id() for _ in range(25)]
    assert all(u.version == 7 for u in generated)
    assert generated == sorted(generated)
    assert len(set(generated)) == len(generated)
    assert ids.parse_id(str(generated[0])) == generated[0]
    assert ids.parse_id(generated[0]) == generated[0]


def test_t_core_03_aes_gcm_round_trip_tamper_and_rotation() -> None:
    """T-CORE-03: AES-GCM round-trip, tamper detection, and key-id rotation."""
    cfg = make_test_settings()
    ring_v1 = crypto.AesGcmKeyring(cfg.pii_keys, "k1")
    ct_v1 = ring_v1.encrypt("Amiya Synthetic", aad=b"tenant:PRBA")
    assert ring_v1.decrypt_text(ct_v1, aad=b"tenant:PRBA") == "Amiya Synthetic"

    # Rotate active key to k2; old k1 ciphertext still decrypts
    ring_v2 = crypto.AesGcmKeyring(cfg.pii_keys, "k2")
    ct_v2 = ring_v2.encrypt(b"raw-bytes")
    assert ring_v2.active_kid == "k2"
    assert ring_v2.decrypt_text(ct_v1, aad=b"tenant:PRBA") == "Amiya Synthetic"
    assert ring_v2.decrypt(ct_v2) == b"raw-bytes"

    # Tampering / wrong AAD / truncated / unknown kid fail
    tampered = bytearray(ct_v1)
    tampered[-1] ^= 0xFF
    with pytest.raises(crypto.CryptoTamperError):
        ring_v2.decrypt(bytes(tampered), aad=b"tenant:PRBA")
    with pytest.raises(crypto.CryptoTamperError):
        ring_v2.decrypt(ct_v1, aad=b"tenant:PRBB")
    with pytest.raises(crypto.CryptoTamperError):
        ring_v2.decrypt(b"\x01")
    with pytest.raises(crypto.CryptoTamperError):
        crypto.AesGcmKeyring({"k2": cfg.pii_keys["k2"]}, "k2").decrypt(ct_v1)


def test_t_core_04_blind_index_and_normalisation() -> None:
    """T-CORE-04: blind index and consortium hash stable across normalisation variants."""
    cfg = make_test_settings()
    bidx = crypto.BlindIndexer(cfg.blind_index_key_bytes)
    chash = crypto.ConsortiumHasher(cfg.consortium_keys, cfg.CONSORTIUM_ACTIVE_KID)

    mobile_variants = ["+91 98765-43210", "09876543210", "919876543210", "9876543210"]
    digests = {bidx.digest(IdentifierType.MOBILE, m) for m in mobile_variants}
    assert len(digests) == 1

    net_ids = {chash.net_id(IdentifierType.MOBILE, m)[1] for m in mobile_variants}
    assert len(net_ids) == 1
    assert net_ids != digests  # separate keys

    assert crypto.normalise(IdentifierType.VPA, " Test.Payer@PRBB ") == "test.payer@prbb"
    assert crypto.normalise(IdentifierType.ACCOUNT, "prba0000001: 0012 3456") == "PRBA0000001:00123456"
    assert crypto.normalise(IdentifierType.DEVICE, " DEV-ABC ") == "dev-abc"

    for bad_type, bad_val in [
        (IdentifierType.MOBILE, "12345"),
        (IdentifierType.VPA, "not-a-vpa"),
        (IdentifierType.ACCOUNT, "missing-colon"),
        (IdentifierType.ACCOUNT, "BADIFSC:123"),
        (IdentifierType.DEVICE, "   "),
    ]:
        with pytest.raises(crypto.InvalidIdentifierError):
            crypto.normalise(bad_type, bad_val)

    assert crypto.constant_time_eq("abc", "abc")
    assert not crypto.constant_time_eq("abc", "abd")


def test_t_core_06_pii_redaction_in_logs() -> None:
    """T-CORE-06: mobiles, VPAs, account numbers, emails, and sensitive fields are redacted."""
    buf = StringIO()
    with patch("sys.stdout", buf):
        logging.configure_logging("INFO")
        logging.bind_log_context(request_id="req-123", tenant_code="PRBA", principal_type="API_CLIENT")
        log = logging.get_logger("test.pii")
        log.info(
            "Payment attempt for +91 98765 43210 to rahul.k@prbb from user@example.test acct 001234567890",
            mobile="9876543210",
            nested={"account_number": "123456789012", "safe": "ok"},
        )
        logging.clear_log_context()

    raw_line = buf.getvalue().strip()
    assert "98765" not in raw_line
    assert "rahul.k@prbb" not in raw_line
    assert "user@example.test" not in raw_line
    assert "001234567890" not in raw_line
    assert "123456789012" not in raw_line

    parsed = json.loads(raw_line)
    assert parsed["request_id"] == "req-123"
    assert parsed["tenant_code"] == "PRBA"
    assert parsed["mobile"] == "[REDACTED]"
    assert parsed["nested"]["account_number"] == "[REDACTED]"
    assert parsed["nested"]["safe"] == "ok"


def test_clock_and_ist_timeutil_boundaries() -> None:
    """Verify Clock implementations and IST midnight boundary calculations."""
    base = datetime(2026, 12, 4, 18, 29, 59, tzinfo=UTC)  # 23:59:59 IST on 2026-12-04
    frozen = clock.FrozenClock(base)
    assert frozen.now() == base

    mutable = clock.MutableClock(base)
    mutable.advance(timedelta(seconds=2))  # 00:00:01 IST on 2026-12-05
    assert timeutil.date_ist(base) == date(2026, 12, 4)
    assert timeutil.date_ist(mutable.now()) == date(2026, 12, 5)

    offset = clock.OffsetClock(frozen, 60)
    assert offset.now() == base + timedelta(seconds=60)

    sys_now = clock.SystemClock().now()
    assert sys_now.tzinfo is UTC

    # Day counting across IST midnight
    dl_before = timeutil.deadline(base, 20, timeutil.DayCounting.CALENDAR_DAYS_IST)
    dl_after = timeutil.deadline(mutable.now(), 20, timeutil.DayCounting.CALENDAR_DAYS_IST)
    assert dl_before == timeutil.eod_ist(date(2026, 12, 24))
    assert dl_after == timeutil.eod_ist(date(2026, 12, 25))
    assert timeutil.sod_ist(date(2026, 12, 5)) == datetime(2026, 12, 4, 18, 30, 0, tzinfo=UTC)
    assert timeutil.deadline(base, 20, timeutil.DayCounting.ELAPSED_24H) == base + timedelta(days=20)

    assert timeutil.notice_due(base, has_digital_contact=True) == base + timedelta(minutes=5)
    assert timeutil.notice_due(base, has_digital_contact=False) == timeutil.eod_ist(date(2026, 12, 5))


def test_pagination_cursor_round_trip_and_tamper() -> None:
    cfg = make_test_settings()
    ts = datetime(2026, 12, 4, 10, 15, 0, tzinfo=UTC)
    row_id = ids.new_id()
    token = pagination.encode_cursor(ts, row_id, cfg.cursor_signing_key_bytes)
    dec_ts, dec_id = pagination.decode_cursor(token, cfg.cursor_signing_key_bytes)
    assert dec_ts == ts
    assert dec_id == row_id

    with pytest.raises(Exception, match="Invalid pagination cursor"):
        pagination.decode_cursor(token + "x", cfg.cursor_signing_key_bytes)
    with pytest.raises(Exception, match="Invalid pagination cursor"):
        pagination.decode_cursor("no-dot", cfg.cursor_signing_key_bytes)


def test_settings_prod_validation() -> None:
    with pytest.raises(ValueError, match="DEMO_ALLOW_CLOCK_OFFSET"):
        make_test_settings(
            ENV="prod",
            PUBLIC_BASE_URL="https://api.example.test",
            CORS_ALLOWED_ORIGINS="https://web.example.test",
            DEMO_ALLOW_CLOCK_OFFSET=True,
        )
    with pytest.raises(ValueError, match="HTTP CORS origin"):
        make_test_settings(
            ENV="prod",
            PUBLIC_BASE_URL="https://api.example.test",
            CORS_ALLOWED_ORIGINS="http://localhost:3000",
        )
    with pytest.raises(ValueError, match="https://"):
        make_test_settings(
            ENV="prod",
            PUBLIC_BASE_URL="http://api.example.test",
            CORS_ALLOWED_ORIGINS="https://web.example.test",
        )
    with pytest.raises(ValueError, match="valid base64"):
        make_test_settings(BLIND_INDEX_KEY="not-base64!")
    with pytest.raises(ValueError, match="exactly 32 bytes"):
        make_test_settings(BLIND_INDEX_KEY="AAAA")
    with pytest.raises(ValueError, match="PII_ACTIVE_KID"):
        make_test_settings(PII_ACTIVE_KID="missing")
    with pytest.raises(ValueError, match="CONSORTIUM_ACTIVE_KID"):
        make_test_settings(CONSORTIUM_ACTIVE_KID="missing")
    with pytest.raises(ValueError, match="METRICS_TOKEN"):
        make_test_settings(METRICS_TOKEN=SecretStr("short"))

    cfg = make_test_settings()
    assert cfg.effective_jwks_url.endswith("/auth/v1/.well-known/jwks.json")
    assert cfg.effective_jwt_issuer.endswith("/auth/v1")
    assert len(cfg.api_key_pepper_bytes) == 32
    assert len(cfg.tick_secret_bytes) == 32


def test_clock_and_crypto_edge_guards() -> None:
    naive = datetime(2026, 12, 4, 12, 0)  # noqa: DTZ001  # deliberate naive test input
    with pytest.raises(ValueError, match="timezone-aware"):
        clock.FrozenClock(naive)
    with pytest.raises(ValueError, match="timezone-aware"):
        clock.MutableClock(naive)
    m = clock.MutableClock(datetime(2026, 12, 4, 12, 0, tzinfo=UTC))
    with pytest.raises(ValueError, match="timezone-aware"):
        m.set_to(naive)
    target = datetime(2026, 12, 5, 0, 0, tzinfo=UTC)
    assert m.set_to(target) == target
    with pytest.raises(ValueError, match="non-negative"):
        clock.OffsetClock(m, -1)
    with pytest.raises(ValueError, match="Naive datetime"):
        timeutil.ensure_utc(naive)
    with pytest.raises(ValueError, match="32 bytes"):
        crypto.BlindIndexer(b"short")
    with pytest.raises(ValueError, match="active_kid"):
        crypto.AesGcmKeyring({"k1": b"a" * 32}, "k2")
    with pytest.raises(ValueError, match="32 bytes"):
        crypto.AesGcmKeyring({"k1": b"short"}, "k1")
    with pytest.raises(ValueError, match="active_kid"):
        crypto.ConsortiumHasher({"c1": b"a" * 32}, "c2")
    with pytest.raises(ValueError, match="32 bytes"):
        crypto.ConsortiumHasher({"c1": b"short"}, "c1")


def test_logging_nested_tuple_and_list_redaction() -> None:
    payload = {
        "items": ["call 9876543210", ("nested@example.test", 42)],
        "narrative": "should-hide",
    }
    redacted = logging.redact_pii_processor(None, "info", payload)
    assert redacted["narrative"] == "[REDACTED]"
    assert "[REDACTED_MOBILE]" in redacted["items"][0]
    assert redacted["items"][1][0] == "[REDACTED_EMAIL]"


async def test_uow_scoped_tx_sets_session_vars_with_mock_engine() -> None:
    mock_conn = AsyncMock()
    mock_cm = AsyncMock()
    mock_cm.__aenter__.return_value = mock_conn
    mock_cm.__aexit__.return_value = False
    mock_engine = MagicMock()
    mock_engine.begin.return_value = mock_cm

    tid = UUID("01930000-0000-7000-8000-000000000011")
    async with uow.tenant_tx(mock_engine, tid):
        pass
    async with uow.network_tx(mock_engine):
        pass
    async with uow.consortium_tx(mock_engine):
        pass
    async with uow.platform_tx(mock_engine):
        pass
    async with uow.system_tx(mock_engine):
        pass
    assert mock_conn.execute.await_count == 10
