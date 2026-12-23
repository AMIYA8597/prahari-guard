"""Application settings loaded from environment variables via pydantic-settings."""

from __future__ import annotations

import base64
import binascii
import ipaddress
import json
from functools import lru_cache
from typing import Literal
from urllib.parse import urlparse

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _decode_b64_32(raw: str, field_name: str) -> bytes:
    try:
        decoded = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError) as exc:
        msg = f"{field_name} must be valid base64"
        raise ValueError(msg) from exc
    if len(decoded) != 32:  # noqa: PLR2004
        msg = f"{field_name} must decode to exactly 32 bytes (got {len(decoded)})"
        raise ValueError(msg)
    return decoded


def _parse_keyring(raw: str, field_name: str) -> dict[str, bytes]:
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        msg = f"{field_name} must be a JSON object mapping kid -> base64 key"
        raise ValueError(msg) from exc
    if not isinstance(parsed, dict) or not parsed:
        msg = f"{field_name} must be a non-empty JSON object"
        raise ValueError(msg)
    out: dict[str, bytes] = {}
    for kid, val in parsed.items():
        if not isinstance(kid, str) or not isinstance(val, str):
            msg = f"{field_name} entries must map string kid to base64 string"
            raise TypeError(msg)
        out[kid] = _decode_b64_32(val, f"{field_name}[{kid}]")
    return out


_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


class Settings(BaseSettings):
    """Typed, validated runtime configuration for PRAHARI."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=True,
    )

    # Environment & HTTP
    ENV: Literal["dev", "test", "demo", "prod"] = "dev"
    LOG_LEVEL: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    PUBLIC_BASE_URL: str = "http://127.0.0.1:8000"
    CORS_ALLOWED_ORIGINS: str = "http://localhost:3000"
    ENFORCE_HTTPS: bool | None = None
    TRUSTED_PROXY_CIDRS: str = "127.0.0.1/32,::1/128,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16"

    # Database
    DATABASE_URL: SecretStr = SecretStr(
        "postgresql+asyncpg://"
        "prahari_api:prahari_api_local_dev@127.0.0.1:54322/postgres"  # pragma: allowlist secret
    )
    WORKER_DATABASE_URL: SecretStr = SecretStr(
        "postgresql+asyncpg://"
        "prahari_worker:prahari_worker_local_dev@127.0.0.1:54322/postgres"  # pragma: allowlist secret
    )
    DB_POOL_SIZE: int = Field(default=5, ge=1, le=50)
    DB_MAX_OVERFLOW: int = Field(default=5, ge=0, le=50)
    DB_STATEMENT_CACHE_SIZE: int = Field(default=100, ge=0, le=1000)
    TEST_DATABASE_URL: SecretStr | None = None

    # Redis & feature store
    REDIS_URL: SecretStr | None = None
    REDIS_MAX_CONNECTIONS: int = Field(default=50, ge=2, le=500)
    # An Idempotency-Key still IN_PROGRESS after this long is treated as abandoned
    # (crashed or timed-out request) and may be taken over by a retry.
    IDEMPOTENCY_IN_PROGRESS_LEASE_SECONDS: int = Field(default=120, ge=5, le=3600)
    FEATURE_STORE_IMPL: Literal["memory", "redis", "postgres", "resilient"] = "resilient"
    FEATURE_STORE_TIMEOUT_MS: int = Field(default=25, ge=5, le=500)
    # Budget for the concurrent Postgres reference-signal read (kept within SCORE_BUDGET_MS).
    FEATURE_STORE_REFERENCE_TIMEOUT_MS: int = Field(default=60, ge=5, le=500)
    SCORE_BUDGET_MS: int = Field(default=80, ge=10, le=1000)
    DECISION_PERSIST_MODE: Literal["sync", "async"] = "sync"

    # Supabase Auth
    SUPABASE_URL: str = "http://127.0.0.1:54321"
    SUPABASE_JWKS_URL: str | None = None
    SUPABASE_JWT_ISSUER: str | None = None
    SUPABASE_JWT_AUDIENCE: str = "authenticated"
    SUPABASE_JWT_SECRET: SecretStr | None = None
    REQUIRE_PRIVILEGED_MFA: bool | None = None

    # Cryptographic key provider & managed Vault/KMS configuration
    KEY_PROVIDER: Literal["env", "vault", "kms"] = "env"
    ALLOW_ENV_KEYS_IN_PROD: bool = False
    VAULT_ADDR: str | None = None
    VAULT_TOKEN: SecretStr | None = None
    VAULT_KV_MOUNT: str = "secret"
    VAULT_KV_PATH: str = "prahari/keys"
    VAULT_NAMESPACE: str | None = None
    KMS_KEY_ID: str | None = None
    KMS_WRAPPED_KEYS_JSON: SecretStr | None = None
    # Bank webhook endpoints as a JSON list of
    # {"tenant_id", "tenant_code", "url", "secret_hex"} (secret >= 32 bytes).
    # Unset means no bank receives webhooks; the worker records that explicitly.
    WEBHOOK_ENDPOINTS_JSON: SecretStr | None = None

    # Env-backed crypto & signing keys (32-byte base64; required when KEY_PROVIDER=env)
    PII_ENCRYPTION_KEYS: SecretStr | None = None
    PII_ACTIVE_KID: str = "k1"
    BLIND_INDEX_KEY: SecretStr | None = None
    CONSORTIUM_HMAC_KEYS: SecretStr | None = None
    CONSORTIUM_ACTIVE_KID: str = "c1"
    API_KEY_PEPPER: SecretStr | None = None
    CURSOR_SIGNING_KEY: SecretStr | None = None
    TICK_SECRET: SecretStr | None = None
    METRICS_TOKEN: SecretStr

    # Worker & scheduler
    RUN_INPROCESS_WORKER: bool = False
    WORKER_BATCH_SIZE: int = Field(default=20, ge=1, le=500)
    WORKER_POLL_INTERVAL_MS: int = Field(default=1000, ge=100, le=60000)
    # Retention purge of operational rows by the worker (finished jobs, published outbox,
    # expired idempotency keys, old nonces, expired revoked tokens). Audit/event tables are
    # append-only and never purged.
    RETENTION_JOBS_DAYS: int = Field(default=14, ge=1, le=3650)
    RETENTION_OUTBOX_DAYS: int = Field(default=7, ge=1, le=3650)
    RETENTION_NONCE_HOURS: int = Field(default=24, ge=1, le=720)
    RETENTION_PURGE_BATCH: int = Field(default=5000, ge=100, le=100000)
    RETENTION_PURGE_INTERVAL_SECONDS: int = Field(default=3600, ge=60, le=86400)

    # Rate limits & body limits
    RATE_LIMIT_PREAUTH_PER_SEC: int = Field(default=60, ge=1, le=5000)
    RATE_LIMIT_SCORE_PER_SEC: int = Field(default=200, ge=1, le=10000)
    RATE_LIMIT_DEFAULT_PER_SEC: int = Field(default=20, ge=1, le=5000)
    RATE_LIMIT_FAIL_CLOSED: bool = False
    MAX_BODY_BYTES: int = Field(default=1048576, ge=1024, le=10485760)
    MAX_BATCH_BODY_BYTES: int = Field(default=5242880, ge=1024, le=52428800)

    # Policy / SOP config paths & demo controls
    SOP_CONFIG_PATH: str = "config/sop/rbi_draft_2026_09_11.yaml"
    POLICY_DEFAULT_PATH: str = "config/policy/default_v1.yaml"
    PAYER_MODEL_PROVIDER: Literal["yaml", "onnx"] = "yaml"
    AI_MANIFEST_PATH: str | None = None
    DEMO_ALLOW_CLOCK_OFFSET: bool = False

    # National cyber-fraud helpline quoted in customer scam warnings (config/notices/SCAM_WARNING_*).
    CYBER_HELPLINE: str = Field(default="1930", min_length=3, max_length=20)

    # Evidence storage & ClamAV (clamd) malware scanner
    EVIDENCE_STORAGE_ROOT: str = "var/evidence_store"
    CLAMD_HOST: str | None = None
    CLAMD_PORT: int = Field(default=3310, ge=1, le=65535)
    CLAMD_SOCKET: str | None = None
    EVIDENCE_SCAN_TIMEOUT_SECONDS: float = Field(default=15.0, ge=0.2, le=120.0)

    # Observability
    OTEL_EXPORTER_OTLP_ENDPOINT: str | None = None

    @field_validator("PII_ENCRYPTION_KEYS", "CONSORTIUM_HMAC_KEYS")
    @classmethod
    def _validate_keyring(cls, val: SecretStr | None) -> SecretStr | None:
        if val is not None:
            _parse_keyring(val.get_secret_value(), "keyring")
        return val

    @field_validator("BLIND_INDEX_KEY", "API_KEY_PEPPER", "CURSOR_SIGNING_KEY", "TICK_SECRET")
    @classmethod
    def _validate_32_byte_secret(cls, val: SecretStr | None) -> SecretStr | None:
        if val is not None:
            _decode_b64_32(val.get_secret_value(), "secret_key")
        return val

    @field_validator("TRUSTED_PROXY_CIDRS")
    @classmethod
    def _validate_trusted_proxy_cidrs(cls, val: str) -> str:
        for item in val.split(","):
            stripped = item.strip()
            if stripped:
                ipaddress.ip_network(stripped, strict=False)
        return val

    @field_validator("METRICS_TOKEN")
    @classmethod
    def _validate_metrics_token(cls, val: SecretStr) -> SecretStr:
        if len(val.get_secret_value().strip()) < 16:  # noqa: PLR2004
            msg = "METRICS_TOKEN must be at least 16 characters"
            raise ValueError(msg)
        return val

    def _validate_env_keys_present(self) -> None:
        required_secrets = {
            "PII_ENCRYPTION_KEYS": self.PII_ENCRYPTION_KEYS,
            "BLIND_INDEX_KEY": self.BLIND_INDEX_KEY,
            "CONSORTIUM_HMAC_KEYS": self.CONSORTIUM_HMAC_KEYS,
            "API_KEY_PEPPER": self.API_KEY_PEPPER,
            "CURSOR_SIGNING_KEY": self.CURSOR_SIGNING_KEY,
            "TICK_SECRET": self.TICK_SECRET,
        }
        missing = [name for name, val in required_secrets.items() if val is None]
        if missing:
            msg = f"Missing required env keys for KEY_PROVIDER=env: {', '.join(missing)}"
            raise ValueError(msg)
        pii_keys = _parse_keyring(
            self.PII_ENCRYPTION_KEYS.get_secret_value(),  # type: ignore[union-attr]
            "PII_ENCRYPTION_KEYS",
        )
        if self.PII_ACTIVE_KID not in pii_keys:
            msg = f"PII_ACTIVE_KID {self.PII_ACTIVE_KID!r} missing from PII_ENCRYPTION_KEYS"
            raise ValueError(msg)

        consortium_keys = _parse_keyring(
            self.CONSORTIUM_HMAC_KEYS.get_secret_value(),  # type: ignore[union-attr]
            "CONSORTIUM_HMAC_KEYS",
        )
        if self.CONSORTIUM_ACTIVE_KID not in consortium_keys:
            msg = f"CONSORTIUM_ACTIVE_KID {self.CONSORTIUM_ACTIVE_KID!r} missing from CONSORTIUM_HMAC_KEYS"
            raise ValueError(msg)

    def _validate_prod_invariants(self) -> None:
        if self.KEY_PROVIDER == "env" and not self.ALLOW_ENV_KEYS_IN_PROD:
            msg = (
                "ENV=prod requires KEY_PROVIDER='vault' or 'kms' "
                "(set ALLOW_ENV_KEYS_IN_PROD=true only for explicit break-glass override)"
            )
            raise ValueError(msg)
        if self.REQUIRE_PRIVILEGED_MFA is False:
            msg = "REQUIRE_PRIVILEGED_MFA cannot be disabled when ENV=prod"
            raise ValueError(msg)
        if self.ENFORCE_HTTPS is False:
            msg = "ENFORCE_HTTPS cannot be disabled when ENV=prod"
            raise ValueError(msg)
        if self.DEMO_ALLOW_CLOCK_OFFSET:
            msg = "DEMO_ALLOW_CLOCK_OFFSET cannot be enabled when ENV=prod"
            raise ValueError(msg)
        for origin in self.cors_origins_list:
            if origin.startswith("http://"):
                msg = f"HTTP CORS origin {origin!r} is forbidden when ENV=prod"
                raise ValueError(msg)
        if self.PUBLIC_BASE_URL.startswith("http://"):
            msg = "PUBLIC_BASE_URL must use https:// when ENV=prod"
            raise ValueError(msg)
        # JWT verification keys fetched over plain HTTP could be swapped by anyone on the path;
        # only a same-host (loopback) endpoint is exempt, since it never crosses a network.
        for name in ("SUPABASE_URL", "SUPABASE_JWKS_URL", "SUPABASE_JWT_ISSUER"):
            val = (getattr(self, name) or "").strip()
            if val.startswith("http://") and urlparse(val).hostname not in _LOOPBACK_HOSTS:
                msg = f"{name} must use https:// when ENV=prod"
                raise ValueError(msg)
        # The default trusts every private range, so any peer on the same network could forge
        # X-Forwarded-For/-Proto (bypassing IP allowlists, per-IP limits and HTTPS checks).
        if "TRUSTED_PROXY_CIDRS" not in self.model_fields_set:
            msg = "ENV=prod requires TRUSTED_PROXY_CIDRS to be set explicitly to the real proxy addresses"
            raise ValueError(msg)

    @model_validator(mode="after")
    def _validate_cross_fields(self) -> Settings:
        if self.KEY_PROVIDER == "env":
            self._validate_env_keys_present()
        elif self.KEY_PROVIDER == "vault":
            if not self.VAULT_ADDR or not self.VAULT_ADDR.strip() or self.VAULT_TOKEN is None:
                msg = "KEY_PROVIDER='vault' requires VAULT_ADDR and VAULT_TOKEN"
                raise ValueError(msg)
            if self.ENV == "prod" and self.VAULT_ADDR.strip().startswith("http://"):
                msg = "VAULT_ADDR must use https:// when ENV=prod"
                raise ValueError(msg)
        elif self.KEY_PROVIDER == "kms" and (
            not self.KMS_KEY_ID or not self.KMS_KEY_ID.strip() or self.KMS_WRAPPED_KEYS_JSON is None
        ):
            msg = "KEY_PROVIDER='kms' requires KMS_KEY_ID and KMS_WRAPPED_KEYS_JSON"
            raise ValueError(msg)

        if self.ENV == "prod":
            self._validate_prod_invariants()
        return self

    @property
    def require_privileged_mfa(self) -> bool:
        if self.REQUIRE_PRIVILEGED_MFA is not None:
            return self.REQUIRE_PRIVILEGED_MFA
        return self.ENV == "prod"

    @property
    def enforce_https(self) -> bool:
        if self.ENFORCE_HTTPS is not None:
            return self.ENFORCE_HTTPS
        return self.ENV == "prod"

    @property
    def trusted_proxy_networks(self) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
        nets: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
        for item in self.TRUSTED_PROXY_CIDRS.split(","):
            stripped = item.strip()
            if stripped:
                nets.append(ipaddress.ip_network(stripped, strict=False))
        return tuple(nets)

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.CORS_ALLOWED_ORIGINS.split(",") if o.strip()]

    @property
    def effective_jwks_url(self) -> str:
        return self.SUPABASE_JWKS_URL or f"{self.SUPABASE_URL.rstrip('/')}/auth/v1/.well-known/jwks.json"

    @property
    def effective_jwt_issuer(self) -> str:
        return self.SUPABASE_JWT_ISSUER or f"{self.SUPABASE_URL.rstrip('/')}/auth/v1"

    @property
    def pii_keys(self) -> dict[str, bytes]:
        if self.PII_ENCRYPTION_KEYS is None:
            msg = "PII_ENCRYPTION_KEYS unavailable directly; use build_key_provider(settings)"
            raise RuntimeError(msg)
        return _parse_keyring(self.PII_ENCRYPTION_KEYS.get_secret_value(), "PII_ENCRYPTION_KEYS")

    @property
    def consortium_keys(self) -> dict[str, bytes]:
        if self.CONSORTIUM_HMAC_KEYS is None:
            msg = "CONSORTIUM_HMAC_KEYS unavailable directly; use build_key_provider(settings)"
            raise RuntimeError(msg)
        return _parse_keyring(self.CONSORTIUM_HMAC_KEYS.get_secret_value(), "CONSORTIUM_HMAC_KEYS")

    @property
    def blind_index_key_bytes(self) -> bytes:
        if self.BLIND_INDEX_KEY is None:
            msg = "BLIND_INDEX_KEY unavailable directly; use build_key_provider(settings)"
            raise RuntimeError(msg)
        return _decode_b64_32(self.BLIND_INDEX_KEY.get_secret_value(), "BLIND_INDEX_KEY")

    @property
    def api_key_pepper_bytes(self) -> bytes:
        if self.API_KEY_PEPPER is None:
            msg = "API_KEY_PEPPER unavailable directly; use build_key_provider(settings)"
            raise RuntimeError(msg)
        return _decode_b64_32(self.API_KEY_PEPPER.get_secret_value(), "API_KEY_PEPPER")

    @property
    def cursor_signing_key_bytes(self) -> bytes:
        if self.CURSOR_SIGNING_KEY is None:
            msg = "CURSOR_SIGNING_KEY unavailable directly; use build_key_provider(settings)"
            raise RuntimeError(msg)
        return _decode_b64_32(self.CURSOR_SIGNING_KEY.get_secret_value(), "CURSOR_SIGNING_KEY")

    @property
    def tick_secret_bytes(self) -> bytes:
        if self.TICK_SECRET is None:
            msg = "TICK_SECRET unavailable directly; use build_key_provider(settings)"
            raise RuntimeError(msg)
        return _decode_b64_32(self.TICK_SECRET.get_secret_value(), "TICK_SECRET")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application Settings."""
    return Settings()
