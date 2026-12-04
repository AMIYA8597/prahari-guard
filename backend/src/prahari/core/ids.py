"""UUIDv7 primary-key generation and parsing."""

from __future__ import annotations

from uuid import UUID

from uuid_utils import uuid7


def new_id() -> UUID:
    """Generate a new RFC 9562 UUIDv7 as a standard-library uuid.UUID."""
    return UUID(bytes=uuid7().bytes)


def parse_id(raw: str | UUID) -> UUID:
    """Parse a UUID string or return an existing UUID instance."""
    if isinstance(raw, UUID):
        return raw
    return UUID(raw)
