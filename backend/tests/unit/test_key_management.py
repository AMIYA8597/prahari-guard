"""Unit tests for KeyProvider implementations, AesGcmKeyring rotation, and prod key guards."""

from __future__ import annotations

import base64
import json
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from prahari.adapters.crypto import (
    EnvKeyProvider,
    KeyProviderConfigurationError,
    KmsDecryptClient,
    KmsEnvelopeKeyProvider,
    VaultConfig,
    VaultKvKeyProvider,
    build_key_provider,
)
from prahari.adapters.db.engine import create_db_engine
from prahari.api.v1.cases import get_cases_repo
from prahari.api.v1.deps_b6 import get_controls_service, get_scoring_service
from prahari.api.v1.holds import _holds_repo
from prahari.api.v1.ingest import get_ingest_service
from prahari.api.v1.trace import get_trace_repo
from prahari.core.clock import SystemClock
from prahari.core.crypto import AesGcmKeyring, CryptoTamperError
from prahari.main import create_app
from prahari.settings import Settings
from tests.conftest import make_test_settings


def _b64(fill: int) -> str:
    return base64.b64encode(bytes([fill]) * 32).decode("ascii")


def test_aes_gcm_keyring_rotation_tamper_and_aad_isolation() -> None:
    k1 = b"\x11" * 32
    k2 = b"\x22" * 32
    ring_v1 = AesGcmKeyring({"k1": k1}, active_kid="k1")
    ring_v2 = AesGcmKeyring({"k1": k1, "k2": k2}, active_kid="k2")
    ring_k2_only = AesGcmKeyring({"k2": k2}, active_kid="k2")

    aad_t1 = b"tenant-1"
    aad_t2 = b"tenant-2"
    blob_v1 = ring_v1.encrypt("Alice Customer", aad=aad_t1)

    assert ring_v2.inspect_kid(blob_v1) == "k1"
    assert ring_v2.needs_rotation(blob_v1) is True
    assert ring_v2.decrypt_text(blob_v1, aad=aad_t1) == "Alice Customer"

    # Cross-tenant AAD mismatch fails authentication
    with pytest.raises(CryptoTamperError, match="authentication failed"):
        ring_v2.decrypt_text(blob_v1, aad=aad_t2)

    # Wrong key only ring rejects unknown kid
    with pytest.raises(CryptoTamperError, match="Unknown encryption key id"):
        ring_k2_only.decrypt_text(blob_v1, aad=aad_t1)

    # Tag tamper and malformed headers rejected
    tampered = bytearray(blob_v1)
    tampered[-1] ^= 0xFF
    with pytest.raises(CryptoTamperError):
        ring_v2.decrypt(bytes(tampered), aad=aad_t1)
    with pytest.raises(CryptoTamperError):
        ring_v2.decrypt(b"\x01")
    with pytest.raises(CryptoTamperError):
        ring_v2.inspect_kid(b"\x00" + b"x" * 20)

    # Zero-downtime rewrap from k1 -> k2 allows dropping k1 afterward
    blob_v2 = ring_v2.rewrap(blob_v1, aad=aad_t1)
    assert ring_v2.inspect_kid(blob_v2) == "k2"
    assert ring_v2.needs_rotation(blob_v2) is False
    assert ring_k2_only.decrypt_text(blob_v2, aad=aad_t1) == "Alice Customer"


def test_env_and_vault_key_providers() -> None:
    settings = make_test_settings()
    env_provider = build_key_provider(settings)
    assert isinstance(env_provider, EnvKeyProvider)
    assert env_provider.provider_name == "env"
    assert env_provider.get_pii_keyring().active_kid == "k1"

    secret_payload = {
        "data": {
            "data": {
                "pii_encryption_keys": {"k1": _b64(1), "k2": _b64(2)},
                "pii_active_kid": "k2",
                "blind_index_key": _b64(3),
                "consortium_hmac_keys": {"c1": _b64(4)},
                "consortium_active_kid": "c1",
                "api_key_pepper": _b64(5),
                "cursor_signing_key": _b64(6),
                "tick_secret": _b64(7),
            }
        }
    }

    def _vault_handler(req: httpx.Request) -> httpx.Response:
        assert req.headers.get("X-Vault-Token") == "s.test-token"
        assert req.url.path == "/v1/kv/data/prahari/prod"
        return httpx.Response(200, json=secret_payload)

    with httpx.Client(transport=httpx.MockTransport(_vault_handler)) as client:
        vault_provider = VaultKvKeyProvider(
            VaultConfig(
                vault_addr="https://vault.internal:8200",
                vault_token="s.test-token",  # noqa: S106  # nosec B106
                kv_mount="kv",
                kv_path="prahari/prod",
            ),
            http_client=client,
        )
    assert vault_provider.provider_name == "vault"
    assert vault_provider.get_pii_keyring().active_kid == "k2"
    assert vault_provider.get_blind_index_key() == bytes([3]) * 32

    with (
        httpx.Client(transport=httpx.MockTransport(lambda _r: httpx.Response(403, json={}))) as denied_client,
        pytest.raises(KeyProviderConfigurationError, match="HTTP 403"),
    ):
        VaultKvKeyProvider(
            VaultConfig(
                vault_addr="https://vault.internal:8200",
                vault_token="bad",  # noqa: S106  # nosec B106
            ),
            http_client=denied_client,
        )


def test_kms_envelope_key_provider_and_prod_fail_closed_settings() -> None:
    class _XorEnvelopeKms(KmsDecryptClient):
        def decrypt(self, *, key_id: str, ciphertext_blob: bytes) -> bytes:
            assert key_id == "arn:aws:kms:ap-south-1:111122223333:key/prahari"
            return bytes(b ^ 0x5A for b in ciphertext_blob)

    def _wrap(fill: int) -> str:
        raw = bytes([fill]) * 32
        return base64.b64encode(bytes(b ^ 0x5A for b in raw)).decode("ascii")

    wrapped_doc: dict[str, Any] = {
        "pii_encryption_keys": {"k1": _wrap(10), "k2": _wrap(11)},
        "pii_active_kid": "k2",
        "blind_index_key": _wrap(12),
        "consortium_hmac_keys": {"c1": _wrap(13)},
        "consortium_active_kid": "c1",
        "api_key_pepper": _wrap(14),
        "cursor_signing_key": _wrap(15),
        "tick_secret": _wrap(16),
    }

    kms_settings = Settings(
        ENV="prod",
        TRUSTED_PROXY_CIDRS="10.0.0.5/32",
        PUBLIC_BASE_URL="https://api.prahari.example",
        CORS_ALLOWED_ORIGINS="https://app.prahari.example",
        KEY_PROVIDER="kms",
        KMS_KEY_ID="arn:aws:kms:ap-south-1:111122223333:key/prahari",
        KMS_WRAPPED_KEYS_JSON=SecretStr(json.dumps(wrapped_doc)),
        METRICS_TOKEN=SecretStr("prod_metrics_token_value_123456"),
    )
    provider = build_key_provider(kms_settings, kms_client=_XorEnvelopeKms())
    assert isinstance(provider, KmsEnvelopeKeyProvider)
    assert provider.get_pii_keyring().active_kid == "k2"

    # Without a live KMS client adapter, build_key_provider must fail closed
    with pytest.raises(KeyProviderConfigurationError, match="failing closed"):
        build_key_provider(kms_settings, kms_client=None)

    # ENV=prod without vault/kms (and without break-glass waiver) fails startup cleanly
    with pytest.raises(ValueError, match="KEY_PROVIDER='vault' or 'kms'"):
        Settings(
            ENV="prod",
            TRUSTED_PROXY_CIDRS="10.0.0.5/32",
            PUBLIC_BASE_URL="https://api.prahari.example",
            CORS_ALLOWED_ORIGINS="https://app.prahari.example",
            KEY_PROVIDER="env",
            PII_ENCRYPTION_KEYS=SecretStr(json.dumps({"k1": _b64(1)})),
            PII_ACTIVE_KID="k1",
            BLIND_INDEX_KEY=SecretStr(_b64(2)),
            CONSORTIUM_HMAC_KEYS=SecretStr(json.dumps({"c1": _b64(3)})),
            CONSORTIUM_ACTIVE_KID="c1",
            API_KEY_PEPPER=SecretStr(_b64(4)),
            CURSOR_SIGNING_KEY=SecretStr(_b64(5)),
            TICK_SECRET=SecretStr(_b64(6)),
            METRICS_TOKEN=SecretStr("prod_metrics_token_value_123456"),
        )

    # ENV=prod rejects plaintext http:// VAULT_ADDR
    with pytest.raises(ValueError, match="https://"):
        Settings(
            ENV="prod",
            TRUSTED_PROXY_CIDRS="10.0.0.5/32",
            PUBLIC_BASE_URL="https://api.prahari.example",
            CORS_ALLOWED_ORIGINS="https://app.prahari.example",
            KEY_PROVIDER="vault",
            VAULT_ADDR="http://vault.internal:8200",
            VAULT_TOKEN=SecretStr("s.test-token"),
            METRICS_TOKEN=SecretStr("prod_metrics_token_value_123456"),
        )


async def test_services_operate_without_env_keys_via_vault_provider() -> None:
    """Verify FastAPI repos & services execute cleanly with KEY_PROVIDER=vault and zero raw env keys."""
    vault_settings = Settings(
        ENV="prod",
        TRUSTED_PROXY_CIDRS="10.0.0.5/32",
        PUBLIC_BASE_URL="https://api.prahari.example",
        CORS_ALLOWED_ORIGINS="https://app.prahari.example",
        KEY_PROVIDER="vault",
        VAULT_ADDR="https://vault.internal:8200",
        VAULT_TOKEN=SecretStr("s.test-token"),
        METRICS_TOKEN=SecretStr("prod_metrics_token_value_123456"),
    )
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(
                200,
                json={
                    "data": {
                        "data": {
                            "pii_encryption_keys": {"k1": _b64(1), "k2": _b64(2)},
                            "pii_active_kid": "k2",
                            "blind_index_key": _b64(3),
                            "consortium_hmac_keys": {"c1": _b64(4)},
                            "consortium_active_kid": "c1",
                            "api_key_pepper": _b64(5),
                            "cursor_signing_key": _b64(6),
                            "tick_secret": _b64(7),
                        }
                    }
                },
            )
        )
    ) as client:
        provider = build_key_provider(vault_settings, vault_http_client=client)

    app = create_app(vault_settings)
    app.state.key_provider = provider
    app.state.clock = SystemClock()
    app.state.db_engine = create_db_engine(vault_settings)
    try:
        req = SimpleNamespace(app=app)
        assert get_cases_repo(req) is not None  # type: ignore[arg-type]
        assert _holds_repo(req) is not None  # type: ignore[arg-type]
        assert get_trace_repo(req) is not None  # type: ignore[arg-type]
        assert get_ingest_service(req)._crypto()[0].active_kid == "k2"  # type: ignore[arg-type]
        assert get_scoring_service(req)._crypto()[1].active_kid == "c1"  # type: ignore[arg-type]
        assert get_controls_service(req) is not None  # type: ignore[arg-type]
    finally:
        await app.state.db_engine.dispose()
