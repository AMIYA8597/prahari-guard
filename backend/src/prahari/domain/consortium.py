"""Pure consortium risk aggregation and S9.12 union-find cluster engine."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Hashable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import TypeVar
from uuid import UUID

from prahari.core.errors import ValidationError
from prahari.domain.enums import (
    ClusterRiskLevel,
    ConsortiumLinkType,
    ConsortiumRiskLevel,
    ConsortiumSignal,
)

T = TypeVar("T", bound=Hashable)

MAX_LOOKUP_BATCH = 500
_QUANT = Decimal("0.0001")
_ZERO = Decimal("0.0000")
_ONE = Decimal("1.0000")

_SIGNAL_WEIGHTS: dict[ConsortiumSignal, Decimal] = {
    ConsortiumSignal.MULE_CONFIRMED: Decimal("0.8500"),
    ConsortiumSignal.MULE_SUSPECT: Decimal("0.4500"),
    ConsortiumSignal.FRAUD_VICTIM_PAYEE: Decimal("0.3000"),
    ConsortiumSignal.RELEASED_GENUINE: Decimal("-0.4500"),
}

_CONFIRMED_THRESHOLD = Decimal("0.8000")
_SUSPECT_THRESHOLD = Decimal("0.4000")
_WATCH_THRESHOLD = Decimal("0.1000")
_CLUSTER_CONFIRMED_MIN = 2
_CLUSTER_SUSPECT_MIN = 3
_DEFAULT_FUND_FLOW_THRESHOLD = Decimal("1.0")


def validate_lookup_batch_size(count: int) -> None:
    """Enforce Section S10.2 / T-CON-04 consortium batch lookup limit (1..500)."""
    if count <= 0 or count > MAX_LOOKUP_BATCH:
        msg = f"Consortium lookup batch size must be between 1 and {MAX_LOOKUP_BATCH}, got {count}"
        raise ValidationError(msg)


class DSU[T: Hashable]:
    """Disjoint-Set Union with iterative path compression and union by size (S9.12)."""

    def __init__(self) -> None:
        self.parent: dict[T, T] = {}
        self.size: dict[T, int] = {}

    def find(self, x: T) -> T:
        if x not in self.parent:
            self.parent[x] = x
            self.size[x] = 1
            return x
        root = x
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[x] != root:
            nxt = self.parent[x]
            self.parent[x] = root
            x = nxt
        return root

    def union(self, a: T, b: T) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return
        if self.size[ra] < self.size[rb]:
            ra, rb = rb, ra
        self.parent[rb] = ra
        self.size[ra] += self.size[rb]

    def components(self) -> list[list[T]]:
        groups: dict[T, list[T]] = {}
        for node in self.parent:
            groups.setdefault(self.find(node), []).append(node)
        return list(groups.values())


@dataclass(frozen=True, slots=True)
class SignalSample:
    """Single consortium risk signal reported by one bank."""

    reporting_tenant_id: UUID
    signal: ConsortiumSignal
    score: Decimal | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class IdentifierRiskAggregate:
    """Aggregated risk tier, score, and distinct reporting bank count for a `net_id`."""

    risk_level: ConsortiumRiskLevel
    score: Decimal
    reporting_banks: int


def latest_signal_per_bank(signals: Sequence[SignalSample]) -> dict[UUID, SignalSample]:
    """Each bank counts once, with its most recent signal: its current opinion of the identifier.

    Without this, one bank re-reporting MULE_SUSPECT five times would escalate an identifier
    to CONFIRMED_MULE on its own (P2 item 20). Ties keep the later entry in input order.
    """
    latest: dict[UUID, SignalSample] = {}
    for sig in signals:
        prev = latest.get(sig.reporting_tenant_id)
        if prev is None or sig.created_at >= prev.created_at:
            latest[sig.reporting_tenant_id] = sig
    return latest


def aggregate_identifier_risk(signals: Sequence[SignalSample]) -> IdentifierRiskAggregate:
    """Recompute risk level and score across all historical signals for one `net_id` (T-CON-03)."""
    if not signals:
        return IdentifierRiskAggregate(
            risk_level=ConsortiumRiskLevel.WATCH,
            score=_ZERO,
            reporting_banks=0,
        )

    latest = latest_signal_per_bank(signals)
    banks = set(latest)
    raw_total = Decimal("0.0000")
    released_count = 0
    for sig in latest.values():
        delta = _SIGNAL_WEIGHTS[sig.signal]
        if sig.signal is ConsortiumSignal.RELEASED_GENUINE:
            released_count += 1
        elif sig.score is not None and sig.score > _ZERO:
            bounded_custom = min(sig.score, _ONE)
            if sig.signal is ConsortiumSignal.MULE_CONFIRMED:
                delta = max(delta, bounded_custom)
            elif sig.signal is ConsortiumSignal.MULE_SUSPECT:
                delta = max(delta, min(bounded_custom, Decimal("0.7500")))
        raw_total += delta

    clamped = min(max(raw_total, _ZERO), _ONE).quantize(_QUANT)
    if clamped >= _CONFIRMED_THRESHOLD:
        level = ConsortiumRiskLevel.CONFIRMED_MULE
    elif clamped >= _SUSPECT_THRESHOLD:
        level = ConsortiumRiskLevel.SUSPECT
    elif clamped > _WATCH_THRESHOLD:
        level = ConsortiumRiskLevel.WATCH
    elif released_count > 0:
        level = ConsortiumRiskLevel.CLEARED
    else:
        level = ConsortiumRiskLevel.WATCH

    return IdentifierRiskAggregate(
        risk_level=level,
        score=clamped,
        reporting_banks=len(banks),
    )


@dataclass(frozen=True, slots=True)
class LinkEdge:
    """Typed link edge between two consortium `net_id` hashes."""

    net_id_a: bytes
    net_id_b: bytes
    link_type: ConsortiumLinkType
    weight: Decimal


@dataclass(frozen=True, slots=True)
class ClusterSummary:
    """Computed DSU cluster summary ready for persistence."""

    cluster_id: UUID
    size: int
    confirmed_count: int
    risk_level: ClusterRiskLevel
    members: tuple[bytes, ...]


def compute_clusters(
    links: Sequence[LinkEdge],
    *,
    node_risks: Mapping[bytes, ConsortiumRiskLevel],
    existing_clusters: Mapping[bytes, UUID | None],
    new_id_fn: Callable[[], UUID],
    fund_flow_threshold: Decimal = _DEFAULT_FUND_FLOW_THRESHOLD,
) -> tuple[dict[bytes, UUID], list[ClusterSummary]]:
    """Compute union-find connected clusters, stable cluster IDs, and S9.12 cluster risk tiers."""
    dsu: DSU[bytes] = DSU()
    for nid in node_risks:
        dsu.find(nid)

    for edge in links:
        include = edge.link_type in (
            ConsortiumLinkType.SAME_ACCOUNT,
            ConsortiumLinkType.SHARED_DEVICE,
        ) or (edge.link_type is ConsortiumLinkType.FUND_FLOW and edge.weight >= fund_flow_threshold)
        if include:
            dsu.union(edge.net_id_a, edge.net_id_b)

    node_to_cluster: dict[bytes, UUID] = {}
    summaries: list[ClusterSummary] = []

    for members in sorted((sorted(c) for c in dsu.components()), key=lambda grp: grp[0]):
        if len(members) < _CLUSTER_CONFIRMED_MIN and members[0] not in node_risks:
            continue
        prior_counts = Counter(cid for m in members if (cid := existing_clusters.get(m)) is not None)
        if prior_counts:
            cluster_id = min(prior_counts.items(), key=lambda kv: (-kv[1], str(kv[0])))[0]
        else:
            cluster_id = new_id_fn()

        confirmed_count = sum(1 for m in members if node_risks.get(m) is ConsortiumRiskLevel.CONFIRMED_MULE)
        suspect_count = sum(1 for m in members if node_risks.get(m) is ConsortiumRiskLevel.SUSPECT)

        if confirmed_count >= _CLUSTER_CONFIRMED_MIN:
            risk = ClusterRiskLevel.CONFIRMED_MULE
        elif confirmed_count >= 1 or suspect_count >= _CLUSTER_SUSPECT_MIN:
            risk = ClusterRiskLevel.SUSPECT
        else:
            risk = ClusterRiskLevel.WATCH

        for m in members:
            node_to_cluster[m] = cluster_id
        summaries.append(
            ClusterSummary(
                cluster_id=cluster_id,
                size=len(members),
                confirmed_count=confirmed_count,
                risk_level=risk,
                members=tuple(members),
            )
        )

    summaries.sort(key=lambda c: (-c.confirmed_count, -c.size, str(c.cluster_id)))
    return node_to_cluster, summaries
