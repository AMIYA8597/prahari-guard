"""Cryptographic primitives: identifier normalisation, AES-256-GCM keyring, HMAC blind/consortium hashes."""

from __future__ import annotations

import hmac
import re
import secrets
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from prahari.core.errors import ValidationError
from prahari.domain.enums import IdentifierType

_AES_KEY_LEN = 32
_NONCE_LEN = 12


class InvalidIdentifierError(ValidationError):
    """Raised when a raw mobile, VPA, account, or device identifier fails normalisation."""


class CryptoTamperError(ValidationError):
    """Raised when AES-GCM decryption fails authentication or format checks."""


def constant_time_eq(a: bytes | str, b: bytes | str) -> bool:
    """Compare two byte strings or UTF-8 strings in constant time."""
    left = a.encode("utf-8") if isinstance(a, str) else a
    right = b.encode("utf-8") if isinstance(b, str) else b
    return hmac.compare_digest(left, right)


def normalise(id_type: IdentifierType, raw: str) -> str:
    """Normalise an identifier per Section S9.1 before hashing."""
    if id_type is IdentifierType.MOBILE:
        digits = re.sub(r"\D", "", raw)
        if len(digits) == 12 and digits.startswith("91"):  # noqa: PLR2004
            digits = digits[2:]
        if len(digits) == 11 and digits.startswith("0"):  # noqa: PLR2004
            digits = digits[1:]
        if not re.fullmatch(r"[6-9]\d{9}", digits):
            msg = "Invalid Indian mobile number"
            raise InvalidIdentifierError(msg)
        return "+91" + digits

    if id_type is IdentifierType.VPA:
        v = raw.strip().lower()
        if not re.fullmatch(r"[a-z0-9.\-_]{2,256}@[a-z][a-z0-9]{1,63}", v):
            msg = "Invalid VPA format"
            raise InvalidIdentifierError(msg)
        return v

    if id_type is IdentifierType.ACCOUNT:
        if ":" not in raw:
            msg = "Account identifier must be 'IFSC:account_number'"
            raise InvalidIdentifierError(msg)
        ifsc, acct = raw.split(":", 1)
        ifsc_norm = ifsc.strip().upper()
        acct_norm = re.sub(r"\s", "", acct)
        if not re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", ifsc_norm) or not acct_norm:
            msg = "Invalid IFSC or account number"
            raise InvalidIdentifierError(msg)
        return f"{ifsc_norm}:{acct_norm}"

    if id_type is IdentifierType.DEVICE:
        dev = raw.strip().lower()
        if not dev:
            msg = "Device identifier cannot be empty"
            raise InvalidIdentifierError(msg)
        return dev

    msg = f"Unsupported identifier type: {id_type!r}"  # pragma: no cover
    raise InvalidIdentifierError(msg)  # pragma: no cover


class AesGcmKeyring:
    """Key-id-prefixed AES-256-GCM encryption/decryption supporting zero-downtime key rotation.

    Wire format: ``len(kid_utf8) [1 byte] || kid_utf8 || nonce [12 bytes] || ciphertext+tag``.
    """

    def __init__(self, keys: Mapping[str, bytes], active_kid: str) -> None:
        if active_kid not in keys:
            msg = f"active_kid {active_kid!r} not in keys"
            raise ValueError(msg)
        for kid, key in keys.items():
            kid_bytes = kid.encode("utf-8")
            if not 1 <= len(kid_bytes) <= 255:  # noqa: PLR2004
                msg = f"kid {kid!r} must be 1..255 UTF-8 bytes"
                raise ValueError(msg)
            if len(key) != _AES_KEY_LEN:
                msg = f"AES-256-GCM key {kid!r} must be 32 bytes"
                raise ValueError(msg)
        self._ciphers = {kid: AESGCM(key) for kid, key in keys.items()}
        self._active_kid = active_kid

    @property
    def active_kid(self) -> str:
        return self._active_kid

    def available_kids(self) -> tuple[str, ...]:
        """Return configured key identifiers supported for decryption."""
        return tuple(self._ciphers.keys())

    def inspect_kid(self, blob: bytes) -> str:
        """Read the key identifier prefix from an encrypted blob without decrypting."""
        if len(blob) < 2:  # noqa: PLR2004
            msg = "Ciphertext blob too short"
            raise CryptoTamperError(msg)
        kid_len = blob[0]
        header_end = 1 + kid_len + _NONCE_LEN
        if kid_len == 0 or len(blob) <= header_end:
            msg = "Malformed ciphertext header"
            raise CryptoTamperError(msg)
        try:
            return blob[1 : 1 + kid_len].decode("utf-8")
        except UnicodeDecodeError as exc:
            msg = "Invalid key id encoding"
            raise CryptoTamperError(msg) from exc

    def needs_rotation(self, blob: bytes) -> bool:
        """Return True when blob was encrypted with a non-active historical key id."""
        return self.inspect_kid(blob) != self._active_kid

    def rewrap(self, blob: bytes, *, aad: bytes | None = None) -> bytes:
        """Decrypt blob with its embedded key id and re-encrypt using active_kid + fresh nonce."""
        plaintext = self.decrypt(blob, aad=aad)
        return self.encrypt(plaintext, aad=aad)

    def encrypt(self, plaintext: str | bytes, *, aad: bytes | None = None) -> bytes:
        """Encrypt plaintext with the active key and a fresh 96-bit random nonce."""
        raw = plaintext.encode("utf-8") if isinstance(plaintext, str) else plaintext
        kid_bytes = self._active_kid.encode("utf-8")
        nonce = secrets.token_bytes(_NONCE_LEN)
        ciphertext = self._ciphers[self._active_kid].encrypt(nonce, raw, aad)
        return bytes([len(kid_bytes)]) + kid_bytes + nonce + ciphertext

    def decrypt(self, blob: bytes, *, aad: bytes | None = None) -> bytes:
        """Decrypt blob by reading its prefixed key id and verifying the GCM tag."""
        if len(blob) < 2:  # noqa: PLR2004
            msg = "Ciphertext blob too short"
            raise CryptoTamperError(msg)
        kid_len = blob[0]
        header_end = 1 + kid_len + _NONCE_LEN
        if kid_len == 0 or len(blob) <= header_end:
            msg = "Malformed ciphertext header"
            raise CryptoTamperError(msg)
        try:
            kid = blob[1 : 1 + kid_len].decode("utf-8")
        except UnicodeDecodeError as exc:
            msg = "Invalid key id encoding"
            raise CryptoTamperError(msg) from exc
        cipher = self._ciphers.get(kid)
        if cipher is None:
            msg = f"Unknown encryption key id: {kid!r}"
            raise CryptoTamperError(msg)
        nonce = blob[1 + kid_len : header_end]
        ciphertext = blob[header_end:]
        try:
            return cipher.decrypt(nonce, ciphertext, aad)
        except InvalidTag as exc:
            msg = "Ciphertext authentication failed"
            raise CryptoTamperError(msg) from exc

    def decrypt_text(self, blob: bytes, *, aad: bytes | None = None) -> str:
        """Decrypt blob and decode as UTF-8."""
        return self.decrypt(blob, aad=aad).decode("utf-8")


class BlindIndexer:
    """Bank-local HMAC-SHA256 blind index generator."""

    def __init__(self, key: bytes) -> None:
        if len(key) != _AES_KEY_LEN:
            msg = "Blind index key must be 32 bytes"
            raise ValueError(msg)
        self._key = key

    def digest(self, id_type: IdentifierType, value: str) -> bytes:
        norm = normalise(id_type, value)
        return hmac.new(self._key, f"{id_type.value}:{norm}".encode(), "sha256").digest()


class ConsortiumHasher:
    """Cross-bank keyed HMAC-SHA256 identifier hasher with key-id rotation."""

    def __init__(self, keys: Mapping[str, bytes], active_kid: str) -> None:
        if active_kid not in keys:
            msg = f"active_kid {active_kid!r} not in consortium keys"
            raise ValueError(msg)
        for kid, key in keys.items():
            if len(key) != _AES_KEY_LEN:
                msg = f"Consortium key {kid!r} must be 32 bytes"
                raise ValueError(msg)
        self._keys = dict(keys)
        self._active_kid = active_kid

    @property
    def active_kid(self) -> str:
        return self._active_kid

    def net_id(
        self,
        id_type: IdentifierType,
        value: str,
        *,
        kid: str | None = None,
    ) -> tuple[str, bytes]:
        use_kid = kid or self._active_kid
        key = self._keys.get(use_kid)
        if key is None:
            msg = f"Unknown consortium key id: {use_kid!r}"
            raise ValueError(msg)
        norm = normalise(id_type, value)
        digest = hmac.new(key, f"{id_type.value}:{norm}".encode(), "sha256").digest()
        return use_kid, digest


@dataclass(frozen=True, slots=True)
class ResolvedKeyMaterial:
    """Validated cryptographic key material resolved from an active KeyProvider."""

    pii_keys: dict[str, bytes]
    pii_active_kid: str
    blind_index_key: bytes
    consortium_keys: dict[str, bytes]
    consortium_active_kid: str
    api_key_pepper: bytes
    cursor_signing_key: bytes
    tick_secret: bytes


class KeyProvider(Protocol):
    """Port for resolving cryptographic keyrings and signing secrets without tying callers to env vars."""

    @property
    def provider_name(self) -> str:
        """Human/audit name of the key provider (e.g. 'env', 'vault', 'kms', 'static')."""
        ...

    def get_pii_keyring(self) -> AesGcmKeyring:
        """Return active AES-256-GCM keyring (supporting historical keys for decryption)."""
        ...

    def get_consortium_hasher(self) -> ConsortiumHasher:
        """Return consortium HMAC-SHA256 hasher."""
        ...

    def get_blind_index_key(self) -> bytes:
        """Return 32-byte blind index HMAC key."""
        ...

    def get_api_key_pepper(self) -> bytes:
        """Return 32-byte API key pepper."""
        ...

    def get_cursor_signing_key(self) -> bytes:
        """Return 32-byte cursor HMAC key."""
        ...

    def get_tick_secret(self) -> bytes:
        """Return 32-byte internal tick HMAC key."""
        ...


class StaticKeyProvider:
    """In-memory KeyProvider backed by validated ResolvedKeyMaterial (for tests or pre-resolved keys)."""

    def __init__(self, material: ResolvedKeyMaterial, *, provider_name: str = "static") -> None:
        self._material = material
        self._provider_name = provider_name
        self._pii_keyring = AesGcmKeyring(material.pii_keys, material.pii_active_kid)
        self._consortium_hasher = ConsortiumHasher(
            material.consortium_keys,
            material.consortium_active_kid,
        )
        for field_name, key_bytes in (
            ("blind_index_key", material.blind_index_key),
            ("api_key_pepper", material.api_key_pepper),
            ("cursor_signing_key", material.cursor_signing_key),
            ("tick_secret", material.tick_secret),
        ):
            if len(key_bytes) != _AES_KEY_LEN:
                msg = f"{field_name} must be 32 bytes"
                raise ValueError(msg)

    @property
    def provider_name(self) -> str:
        return self._provider_name

    def get_pii_keyring(self) -> AesGcmKeyring:
        return self._pii_keyring

    def get_consortium_hasher(self) -> ConsortiumHasher:
        return self._consortium_hasher

    def get_blind_index_key(self) -> bytes:
        return self._material.blind_index_key

    def get_api_key_pepper(self) -> bytes:
        return self._material.api_key_pepper

    def get_cursor_signing_key(self) -> bytes:
        return self._material.cursor_signing_key

    def get_tick_secret(self) -> bytes:
        return self._material.tick_secret
