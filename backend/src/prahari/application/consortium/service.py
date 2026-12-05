"""Application orchestration for consortium signal sharing, lookup, and DSU clustering."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from prahari.core.clock import Clock
from prahari.core.errors import NotFoundError, ValidationError
from prahari.core.pagination import Page, decode_cursor, encode_cursor
from prahari.domain.consortium import MAX_LOOKUP_BATCH, validate_lookup_batch_size
from prahari.domain.enums import (
    ClusterRiskLevel,
    ConsortiumLinkType,
    ConsortiumSignal,
    IdentifierType,
)
from prahari.ports.consortium import (
    ConsortiumActor,
    ConsortiumClusterDetail,
    ConsortiumClusterSummary,
    ConsortiumLookupHit,
    ConsortiumRepository,
    ConsortiumSignalReceipt,
    LinkInput,
    ShareSignalCmd,
)


def parse_net_id_hex(raw_hex: str) -> bytes:
    """Decode a 64-character hex string representing a 32-byte HMAC-SHA256 `net_id`."""
    cleaned = raw_hex.strip().lower()
    if len(cleaned) != 64:  # noqa: PLR2004
        msg = "net_id must be a 64-char hex-encoded SHA-256 digest (no raw PII)"
        raise ValidationError(msg)
    try:
        return bytes.fromhex(cleaned)
    except ValueError as exc:
        msg = "Invalid hex characters in net_id"
        raise ValidationError(msg) from exc


@dataclass(frozen=True, slots=True)
class ShareLinkInput:
    """Normalized link input from API schema."""

    net_id_a: bytes
    net_id_b: bytes
    link_type: ConsortiumLinkType
    weight: Decimal


@dataclass(frozen=True, slots=True)
class ShareSignalInput:
    """Application input for submitting a consortium risk signal."""

    key_id: str
    net_id: bytes
    id_type: IdentifierType
    signal: ConsortiumSignal
    score: Decimal | None
    evidence_ref: str | None
    links: tuple[ShareLinkInput, ...] = ()


class ConsortiumService:
    """Use-case service for consortium risk sharing, lookup, and hub cluster exploration."""

    def __init__(
        self,
        *,
        repo: ConsortiumRepository,
        clock: Clock,
        cursor_signing_key: bytes,
    ) -> None:
        self.repo = repo
        self.clock = clock
        self.cursor_signing_key = cursor_signing_key

    async def share_signal(
        self,
        *,
        actor: ConsortiumActor,
        payload: ShareSignalInput,
    ) -> ConsortiumSignalReceipt:
        return await self.repo.share_signal(
            ShareSignalCmd(
                actor=actor,
                key_id=payload.key_id,
                net_id=payload.net_id,
                id_type=payload.id_type,
                signal=payload.signal,
                score=payload.score,
                evidence_ref=payload.evidence_ref,
                links=tuple(
                    LinkInput(
                        net_id_a=lk.net_id_a,
                        net_id_b=lk.net_id_b,
                        link_type=lk.link_type,
                        weight=lk.weight,
                    )
                    for lk in payload.links
                ),
                now=self.clock.now(),
            )
        )

    async def lookup_batch(
        self,
        *,
        tenant_id: UUID,
        net_id_hexes: list[str],
    ) -> list[ConsortiumLookupHit]:
        validate_lookup_batch_size(len(net_id_hexes))
        if len(net_id_hexes) > MAX_LOOKUP_BATCH:  # pragma: no cover
            msg = f"Maximum {MAX_LOOKUP_BATCH} identifiers per lookup"
            raise ValidationError(msg)
        net_ids = [parse_net_id_hex(h) for h in net_id_hexes]
        return await self.repo.lookup_batch(tenant_id=tenant_id, net_ids=net_ids)

    async def recompute_clusters(self) -> list[ConsortiumClusterSummary]:
        return await self.repo.recompute_clusters(now=self.clock.now())

    async def list_clusters(
        self,
        *,
        risk_level: ClusterRiskLevel | None = None,
        limit: int = 50,
        cursor: str | None = None,
    ) -> Page[ConsortiumClusterSummary]:
        after = decode_cursor(cursor, self.cursor_signing_key) if cursor else None
        rows = await self.repo.list_clusters(
            risk_level=risk_level,
            limit=limit + 1,
            after=after,
        )
        has_more = len(rows) > limit
        items = rows[:limit]
        next_cursor = (
            encode_cursor(items[-1].computed_at, items[-1].cluster_id, self.cursor_signing_key)
            if has_more and items
            else None
        )
        return Page(items=items, next_cursor=next_cursor, has_more=has_more)

    async def get_cluster(self, *, cluster_id: UUID) -> ConsortiumClusterDetail:
        detail = await self.repo.get_cluster(cluster_id=cluster_id)
        if detail is None:
            msg = "Consortium cluster not found"
            raise NotFoundError(msg)
        return detail
