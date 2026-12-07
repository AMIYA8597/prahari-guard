"""Application helpers for API client credential generation and provisioning."""

from __future__ import annotations

import base64
import hmac
import secrets
from dataclasses import dataclass
from uuid import UUID

from prahari.core.clock import Clock
from prahari.core.crypto import AesGcmKeyring, KeyProvider
from prahari.core.ids import new_id
from prahari.domain.authz import validate_machine_scopes
from prahari.ports.auth import ApiClientSummary, AuthRepository, CreateApiClientCmd
from prahari.settings import Settings

_ALNUM = "abcdefghijklmnopqrstuvwxyz0123456789"
_BASE62 = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"


def _rand_chars(alphabet: str, length: int) -> str:
    return "".join(secrets.choice(alphabet) for _ in range(length))


@dataclass(frozen=True)
class IssueApiClientInput:
    tenant_id: UUID
    name: str
    scopes: list[str]
    allowed_ips: list[str] | None
    created_by: UUID
    environment: str = "test"


@dataclass(frozen=True)
class IssuedApiClient:
    summary: ApiClientSummary
    api_key: str
    signing_secret_b64: str


async def issue_api_client(
    *,
    repo: AuthRepository,
    settings: Settings,
    clock: Clock,
    params: IssueApiClientInput,
    key_provider: KeyProvider | None = None,
) -> IssuedApiClient:
    """Create a new API client, returning raw key and signing secret once."""
    clean_scopes = validate_machine_scopes(params.scopes)
    env_tag = "live" if params.environment == "live" else "test"
    prefix = f"prk_{env_tag}_{_rand_chars(_ALNUM, 8)}"
    secret_part = _rand_chars(_BASE62, 32)
    full_key = f"{prefix}_{secret_part}"
    pepper = key_provider.get_api_key_pepper() if key_provider is not None else settings.api_key_pepper_bytes
    key_hash = hmac.new(pepper, full_key.encode("utf-8"), "sha256").digest()

    signing_secret = secrets.token_bytes(32)
    keyring = (
        key_provider.get_pii_keyring()
        if key_provider is not None
        else AesGcmKeyring(settings.pii_keys, settings.PII_ACTIVE_KID)
    )
    signing_secret_enc = keyring.encrypt(signing_secret)

    summary = await repo.create_api_client(
        CreateApiClientCmd(
            client_id=new_id(),
            tenant_id=params.tenant_id,
            name=params.name,
            key_prefix=prefix,
            key_hash=key_hash,
            signing_secret_enc=signing_secret_enc,
            scopes=clean_scopes,
            allowed_ips=params.allowed_ips,
            created_by=params.created_by,
            created_at=clock.now(),
        )
    )
    return IssuedApiClient(
        summary=summary,
        api_key=full_key,
        signing_secret_b64=base64.b64encode(signing_secret).decode("ascii"),
    )
