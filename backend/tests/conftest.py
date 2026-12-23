"""Shared pytest fixtures for PRAHARI test suites."""

from __future__ import annotations

import base64
import json
from typing import Any

import pytest
from pydantic import SecretStr

from prahari.core.crypto import AesGcmKeyring
from prahari.settings import Settings


def _b64_key(fill: int) -> str:
    return base64.b64encode(bytes([fill]) * 32).decode("ascii")


def make_test_settings(**overrides: Any) -> Settings:
    """Construct deterministic test Settings without reading external secrets."""
    defaults: dict[str, Any] = {
        "ENV": "test",
        "LOG_LEVEL": "INFO",
        # Explicit, as ENV=prod requires (same ranges as the dev default).
        "TRUSTED_PROXY_CIDRS": "127.0.0.1/32,::1/128,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16",
        "PII_ENCRYPTION_KEYS": SecretStr(json.dumps({"k1": _b64_key(1), "k2": _b64_key(2)})),
        "PII_ACTIVE_KID": "k1",
        "BLIND_INDEX_KEY": SecretStr(_b64_key(3)),
        "CONSORTIUM_HMAC_KEYS": SecretStr(json.dumps({"c1": _b64_key(4), "c2": _b64_key(5)})),
        "CONSORTIUM_ACTIVE_KID": "c1",
        "API_KEY_PEPPER": SecretStr(_b64_key(6)),
        "CURSOR_SIGNING_KEY": SecretStr(_b64_key(7)),
        "TICK_SECRET": SecretStr(_b64_key(8)),
        "METRICS_TOKEN": SecretStr("test_metrics_token_value_1234"),
        "ALLOW_ENV_KEYS_IN_PROD": True,
        "MAX_BODY_BYTES": 1048576,
        "MAX_BATCH_BODY_BYTES": 5242880,
    }
    defaults.update(overrides)
    return Settings(**defaults)


@pytest.fixture
def test_settings() -> Settings:
    return make_test_settings()


def make_test_keyring() -> AesGcmKeyring:
    """PII keyring built from the deterministic test settings."""
    s = make_test_settings()
    return AesGcmKeyring(s.pii_keys, s.PII_ACTIVE_KID)
