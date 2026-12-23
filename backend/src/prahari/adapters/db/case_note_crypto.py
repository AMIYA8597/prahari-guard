"""At-rest encryption for analyst case-note bodies (R13), shared by the case and investigator repos."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from prahari.core.crypto import AesGcmKeyring


def _aad(tenant_id: UUID) -> bytes:
    # Binding the ciphertext to its tenant means a row copied into another tenant cannot decrypt.
    return str(tenant_id).encode("utf-8")


def encrypt_note_body(keyring: AesGcmKeyring, *, tenant_id: UUID, body: str) -> bytes:
    return keyring.encrypt(body, aad=_aad(tenant_id))


def read_note_body(keyring: AesGcmKeyring, row: Any) -> str:
    """Decrypt ``body_enc``; a row not yet backfilled still carries legacy plaintext ``body``.

    The database guarantees exactly one of the two columns is set. Decryption failures
    (wrong tenant, tampering) raise instead of being masked.
    """
    blob = row.body_enc
    if blob is not None:
        return keyring.decrypt_text(bytes(blob), aad=_aad(row.tenant_id))
    return str(row.body)
