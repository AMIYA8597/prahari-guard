"""Application settings loaded from environment variables via pydantic-settings."""

from __future__ import annotations

import base64
import binascii
import json
from functools import lru_cache
from typing import Literal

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
    FEATURE_STORE_IMPL: Literal["memory", "redis", "postgres", "resilient"] = "resilient"
    FEATURE_STORE_TIMEOUT_MS: int = Field(default=25, ge=5, le=500)
    SCORE_BUDGET_MS: int = Field(default=80, ge=10, le=1000)
    DECISION_PERSIST_MODE: Literal["sync", "async"] = "sync"

    # Supabase Auth
    SUPABASE_URL: str = "http://127.0.0.1:54321"
    SUPABASE_JWKS_URL: str | None = None
    SUPABASE_JWT_ISSUER: str | None = None
    SUPABASE_JWT_AUDIENCE: str = "authenticated"
    SUPABASE_JWT_SECRET: SecretStr | None = None

    # Crypto & signing keys (32-byte base64)
    PII_ENCRYPTION_KEYS: SecretStr
    PII_ACTIVE_KID: str = "k1"
    BLIND_INDEX_KEY: SecretStr
    CONSORTIUM_HMAC_KEYS: SecretStr
    CONSORTIUM_ACTIVE_KID: str = "c1"
    API_KEY_PEPPER: SecretStr
    CURSOR_SIGNING_KEY: SecretStr
    TICK_SECRET: SecretStr
    METRICS_TOKEN: SecretStr

    # Worker & scheduler
    RUN_INPROCESS_WORKER: bool = True
    WORKER_BATCH_SIZE: int = Field(default=20, ge=1, le=500)
    WORKER_POLL_INTERVAL_MS: int = Field(default=1000, ge=100, le=60000)

    # Rate limits & body limits
    RATE_LIMIT_SCORE_PER_SEC: int = Field(default=200, ge=1, le=10000)
    RATE_LIMIT_DEFAULT_PER_SEC: int = Field(default=20, ge=1, le=5000)
    MAX_BODY_BYTES: int = Field(default=1048576, ge=1024, le=10485760)
    MAX_BATCH_BODY_BYTES: int = Field(default=5242880, ge=1024, le=52428800)

    # Policy / SOP config paths & demo controls
    SOP_CONFIG_PATH: str = "config/sop/rbi_draft_2026_09_11.yaml"
    POLICY_DEFAULT_PATH: str = "config/policy/default_v1.yaml"
    DEMO_ALLOW_CLOCK_OFFSET: bool = False

    # Observability
    OTEL_EXPORTER_OTLP_ENDPOINT: str | None = None

    @field_validator("PII_ENCRYPTION_KEYS", "CONSORTIUM_HMAC_KEYS")
    @classmethod
    def _validate_keyring(cls, val: SecretStr) -> SecretStr:
        _parse_keyring(val.get_secret_value(), "keyring")
        return val

    @field_validator("BLIND_INDEX_KEY", "API_KEY_PEPPER", "CURSOR_SIGNING_KEY", "TICK_SECRET")
    @classmethod
    def _validate_32_byte_secret(cls, val: SecretStr) -> SecretStr:
        _decode_b64_32(val.get_secret_value(), "secret_key")
        return val

    @field_validator("METRICS_TOKEN")
    @classmethod
    def _validate_metrics_token(cls, val: SecretStr) -> SecretStr:
        if len(val.get_secret_value().strip()) < 16:  # noqa: PLR2004
            msg = "METRICS_TOKEN must be at least 16 characters"
            raise ValueError(msg)
        return val

    @model_validator(mode="after")
    def _validate_cross_fields(self) -> Settings:
        pii_keys = _parse_keyring(self.PII_ENCRYPTION_KEYS.get_secret_value(), "PII_ENCRYPTION_KEYS")
        if self.PII_ACTIVE_KID not in pii_keys:
            msg = f"PII_ACTIVE_KID {self.PII_ACTIVE_KID!r} missing from PII_ENCRYPTION_KEYS"
            raise ValueError(msg)

        consortium_keys = _parse_keyring(self.CONSORTIUM_HMAC_KEYS.get_secret_value(), "CONSORTIUM_HMAC_KEYS")
        if self.CONSORTIUM_ACTIVE_KID not in consortium_keys:
            msg = f"CONSORTIUM_ACTIVE_KID {self.CONSORTIUM_ACTIVE_KID!r} missing from CONSORTIUM_HMAC_KEYS"
            raise ValueError(msg)

        if self.ENV == "prod":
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
        return self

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
        return _parse_keyring(self.PII_ENCRYPTION_KEYS.get_secret_value(), "PII_ENCRYPTION_KEYS")

    @property
    def consortium_keys(self) -> dict[str, bytes]:
        return _parse_keyring(self.CONSORTIUM_HMAC_KEYS.get_secret_value(), "CONSORTIUM_HMAC_KEYS")

    @property
    def blind_index_key_bytes(self) -> bytes:
        return _decode_b64_32(self.BLIND_INDEX_KEY.get_secret_value(), "BLIND_INDEX_KEY")

    @property
    def api_key_pepper_bytes(self) -> bytes:
        return _decode_b64_32(self.API_KEY_PEPPER.get_secret_value(), "API_KEY_PEPPER")

    @property
    def cursor_signing_key_bytes(self) -> bytes:
        return _decode_b64_32(self.CURSOR_SIGNING_KEY.get_secret_value(), "CURSOR_SIGNING_KEY")

    @property
    def tick_secret_bytes(self) -> bytes:
        return _decode_b64_32(self.TICK_SECRET.get_secret_value(), "TICK_SECRET")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application Settings."""
    return Settings()
