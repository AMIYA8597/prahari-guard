"""Managed key provider implementations: Env, HashiCorp Vault KV v2 HTTP, and KMS envelope."""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from prahari.core.crypto import KeyProvider, ResolvedKeyMaterial, StaticKeyProvider
from prahari.settings import Settings, _decode_b64_32, _parse_keyring


class KeyProviderConfigurationError(RuntimeError):
    """Raised fail-closed when configured KeyProvider cannot resolve required key material."""


class KmsDecryptClient(Protocol):
    """Protocol for cloud KMS / HSM envelope unwrapping clients."""

    def decrypt(self, *, key_id: str, ciphertext_blob: bytes) -> bytes:
        """Return 32-byte plaintext data key unwrapped under KMS `key_id`."""
        ...


class EnvKeyProvider(StaticKeyProvider):
    """KeyProvider loading validated base64 key material from application Settings."""

    def __init__(self, settings: Settings) -> None:
        if settings.PII_ENCRYPTION_KEYS is None or settings.CONSORTIUM_HMAC_KEYS is None:
            msg = "Environment keyrings missing for EnvKeyProvider"
            raise KeyProviderConfigurationError(msg)
        material = ResolvedKeyMaterial(
            pii_keys=settings.pii_keys,
            pii_active_kid=settings.PII_ACTIVE_KID,
            blind_index_key=settings.blind_index_key_bytes,
            consortium_keys=settings.consortium_keys,
            consortium_active_kid=settings.CONSORTIUM_ACTIVE_KID,
            api_key_pepper=settings.api_key_pepper_bytes,
            cursor_signing_key=settings.cursor_signing_key_bytes,
            tick_secret=settings.tick_secret_bytes,
        )
        super().__init__(material, provider_name="env")


def _parse_vault_keyring_field(data: dict[str, Any], key: str) -> dict[str, bytes]:
    raw = data.get(key)
    if isinstance(raw, str):
        return _parse_keyring(raw, key)
    if isinstance(raw, dict) and raw:
        out: dict[str, bytes] = {}
        for kid, val in raw.items():
            if not isinstance(kid, str) or not isinstance(val, str):
                msg = f"Vault field {key} must map string kid to base64 key"
                raise KeyProviderConfigurationError(msg)
            out[kid] = _decode_b64_32(val, f"{key}[{kid}]")
        return out
    msg = f"Vault secret missing valid {key} mapping"
    raise KeyProviderConfigurationError(msg)


def _decode_required_b64_32(data: dict[str, Any], key: str) -> bytes:
    val = data.get(key)
    if not isinstance(val, str) or not val.strip():
        msg = f"Vault/KMS key payload missing {key}"
        raise KeyProviderConfigurationError(msg)
    return _decode_b64_32(val.strip(), key)


@dataclass(frozen=True, slots=True)
class VaultConfig:
    """Configuration for connecting to HashiCorp Vault KV v2."""

    vault_addr: str
    vault_token: str
    kv_mount: str = "secret"
    kv_path: str = "prahari/keys"
    namespace: str | None = None
    timeout_seconds: float = 5.0


class VaultKvKeyProvider(StaticKeyProvider):
    """HashiCorp Vault KV v2 HTTP client resolving versioned PRAHARI key material at startup."""

    def __init__(
        self,
        config: VaultConfig,
        *,
        http_client: httpx.Client | None = None,
    ) -> None:
        base = config.vault_addr.rstrip("/")
        mount = config.kv_mount.strip("/")
        path = config.kv_path.strip("/")
        url = f"{base}/v1/{mount}/data/{path}"
        headers = {"X-Vault-Token": config.vault_token}
        if config.namespace:
            headers["X-Vault-Namespace"] = config.namespace

        own_client = http_client is None
        client = http_client or httpx.Client(timeout=config.timeout_seconds)
        try:
            resp = client.get(url, headers=headers)
        except httpx.HTTPError as exc:
            msg = f"Unable to reach Vault at {base}: {type(exc).__name__}"
            raise KeyProviderConfigurationError(msg) from exc
        finally:
            if own_client:
                client.close()

        if resp.status_code != 200:  # noqa: PLR2004
            msg = f"Vault returned HTTP {resp.status_code} fetching {mount}/data/{path}"
            raise KeyProviderConfigurationError(msg)

        try:
            body = resp.json()
            secret_data = body["data"]["data"]
        except (ValueError, KeyError, TypeError) as exc:
            msg = "Malformed Vault KV v2 JSON response"
            raise KeyProviderConfigurationError(msg) from exc
        if not isinstance(secret_data, dict):
            msg = "Vault data.data must be a JSON object"
            raise KeyProviderConfigurationError(msg)

        pii_keys = _parse_vault_keyring_field(secret_data, "pii_encryption_keys")
        consortium_keys = _parse_vault_keyring_field(secret_data, "consortium_hmac_keys")
        pii_active_kid = str(secret_data.get("pii_active_kid", "")).strip()
        consortium_active_kid = str(secret_data.get("consortium_active_kid", "")).strip()
        if pii_active_kid not in pii_keys:
            msg = f"Vault pii_active_kid {pii_active_kid!r} not present in pii_encryption_keys"
            raise KeyProviderConfigurationError(msg)
        if consortium_active_kid not in consortium_keys:
            msg = f"Vault consortium_active_kid {consortium_active_kid!r} not present in consortium_hmac_keys"
            raise KeyProviderConfigurationError(msg)

        material = ResolvedKeyMaterial(
            pii_keys=pii_keys,
            pii_active_kid=pii_active_kid,
            blind_index_key=_decode_required_b64_32(secret_data, "blind_index_key"),
            consortium_keys=consortium_keys,
            consortium_active_kid=consortium_active_kid,
            api_key_pepper=_decode_required_b64_32(secret_data, "api_key_pepper"),
            cursor_signing_key=_decode_required_b64_32(secret_data, "cursor_signing_key"),
            tick_secret=_decode_required_b64_32(secret_data, "tick_secret"),
        )
        super().__init__(material, provider_name="vault")


class KmsEnvelopeKeyProvider(StaticKeyProvider):
    """Envelope KeyProvider unwrapping base64-encoded KMS ciphertext DEKs via a KmsDecryptClient."""

    def __init__(
        self,
        *,
        key_id: str,
        wrapped_payload_json: str,
        kms_client: KmsDecryptClient,
    ) -> None:
        try:
            doc = json.loads(wrapped_payload_json)
        except json.JSONDecodeError as exc:
            msg = "KMS_WRAPPED_KEYS_JSON must be valid JSON"
            raise KeyProviderConfigurationError(msg) from exc
        if not isinstance(doc, dict):
            msg = "KMS_WRAPPED_KEYS_JSON must be a JSON object"
            raise KeyProviderConfigurationError(msg)

        def _unwrap_32(wrapped_b64: str, label: str) -> bytes:
            try:
                blob = base64.b64decode(wrapped_b64, validate=True)
            except Exception as exc:
                msg = f"Invalid base64 ciphertext for {label}"
                raise KeyProviderConfigurationError(msg) from exc
            raw = kms_client.decrypt(key_id=key_id, ciphertext_blob=blob)
            if len(raw) != 32:  # noqa: PLR2004
                msg = f"Unwrapped KMS key {label} must be 32 bytes (got {len(raw)})"
                raise KeyProviderConfigurationError(msg)
            return raw

        raw_pii = doc.get("pii_encryption_keys")
        raw_consortium = doc.get("consortium_hmac_keys")
        if not isinstance(raw_pii, dict) or not raw_pii:
            msg = "KMS payload missing pii_encryption_keys mapping"
            raise KeyProviderConfigurationError(msg)
        if not isinstance(raw_consortium, dict) or not raw_consortium:
            msg = "KMS payload missing consortium_hmac_keys mapping"
            raise KeyProviderConfigurationError(msg)

        pii_keys = {str(k): _unwrap_32(str(v), f"pii[{k}]") for k, v in raw_pii.items()}
        consortium_keys = {str(k): _unwrap_32(str(v), f"consortium[{k}]") for k, v in raw_consortium.items()}
        pii_active_kid = str(doc.get("pii_active_kid", "")).strip()
        consortium_active_kid = str(doc.get("consortium_active_kid", "")).strip()
        if pii_active_kid not in pii_keys or consortium_active_kid not in consortium_keys:
            msg = "Active key id missing from KMS unwrapped keyrings"
            raise KeyProviderConfigurationError(msg)

        material = ResolvedKeyMaterial(
            pii_keys=pii_keys,
            pii_active_kid=pii_active_kid,
            blind_index_key=_unwrap_32(str(doc.get("blind_index_key", "")), "blind_index_key"),
            consortium_keys=consortium_keys,
            consortium_active_kid=consortium_active_kid,
            api_key_pepper=_unwrap_32(str(doc.get("api_key_pepper", "")), "api_key_pepper"),
            cursor_signing_key=_unwrap_32(str(doc.get("cursor_signing_key", "")), "cursor_signing_key"),
            tick_secret=_unwrap_32(str(doc.get("tick_secret", "")), "tick_secret"),
        )
        super().__init__(material, provider_name="kms")


def build_key_provider(
    settings: Settings,
    *,
    kms_client: KmsDecryptClient | None = None,
    vault_http_client: httpx.Client | None = None,
) -> KeyProvider:
    """Resolve active KeyProvider per `Settings.KEY_PROVIDER` (failing closed on missing config)."""
    if settings.KEY_PROVIDER == "env":
        return EnvKeyProvider(settings)
    if settings.KEY_PROVIDER == "vault":
        if not settings.VAULT_ADDR or settings.VAULT_TOKEN is None:
            msg = "VAULT_ADDR and VAULT_TOKEN required when KEY_PROVIDER='vault'"
            raise KeyProviderConfigurationError(msg)
        return VaultKvKeyProvider(
            VaultConfig(
                vault_addr=settings.VAULT_ADDR,
                vault_token=settings.VAULT_TOKEN.get_secret_value(),
                kv_mount=settings.VAULT_KV_MOUNT,
                kv_path=settings.VAULT_KV_PATH,
                namespace=settings.VAULT_NAMESPACE,
            ),
            http_client=vault_http_client,
        )
    if settings.KEY_PROVIDER == "kms":
        if kms_client is None:
            msg = (
                "KEY_PROVIDER='kms' requires an injected cloud/HSM KmsDecryptClient; "
                "failing closed rather than fabricating KMS decryption"
            )
            raise KeyProviderConfigurationError(msg)
        if not settings.KMS_KEY_ID or settings.KMS_WRAPPED_KEYS_JSON is None:
            msg = "KMS_KEY_ID and KMS_WRAPPED_KEYS_JSON required when KEY_PROVIDER='kms'"
            raise KeyProviderConfigurationError(msg)
        return KmsEnvelopeKeyProvider(
            key_id=settings.KMS_KEY_ID,
            wrapped_payload_json=settings.KMS_WRAPPED_KEYS_JSON.get_secret_value(),
            kms_client=kms_client,
        )
    msg = f"Unsupported KEY_PROVIDER: {settings.KEY_PROVIDER!r}"  # pragma: no cover
    raise KeyProviderConfigurationError(msg)  # pragma: no cover
