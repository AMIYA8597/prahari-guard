"""Pure golden-hour event-driven taint propagation and graph builder (S9.11)."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from heapq import heappop, heappush
from itertools import count
from typing import Protocol
from uuid import UUID

from prahari.core.money import largest_remainder_allocate
from prahari.core.timeutil import ensure_utc
from prahari.domain.enums import PaymentRail, TraceStrategy

EXIT_RAILS: frozenset[PaymentRail] = frozenset(
    {PaymentRail.ATM_CASH, PaymentRail.CARD_POS, PaymentRail.CARD_ECOM}
)


@dataclass(frozen=True, slots=True)
class AccountKey:
    """Network-wide canonical identifier for a bank account across tenants."""

    tenant_id: UUID
    account_id: UUID

    @property
    def key(self) -> str:
        return f"{self.tenant_id}:{self.account_id}"


@dataclass(frozen=True, slots=True)
class SeedCredit:
    """Initial tainted credit leg resolved from a victim complaint's RRN."""

    account: AccountKey
    amount_paise: int
    at: datetime
    txn_id: UUID | None = None
    rrn: str | None = None


@dataclass(frozen=True, slots=True)
class DebitRecord:
    """Outgoing debit leg fetched chronologically for a visited account."""

    txn_id: UUID
    account: AccountKey
    at: datetime
    amount_paise: int
    rail: PaymentRail
    balance_after_paise: int | None
    rrn: str | None


@dataclass(frozen=True, slots=True)
class TraceParams:
    """Bounded golden-hour trace parameters (defaults matching S9.11)."""

    now: datetime
    window: timedelta = timedelta(hours=72)
    max_hops: int = 6
    max_nodes: int = 500
    max_debits_per_node: int = 200
    min_follow_paise: int = 10_000  # ₹100
    min_hold_paise: int = 100_000  # ₹1,000 (RBI SOP minimum)


@dataclass(slots=True)
class TaintLot:
    """Remaining tainted funds slice at an account with provenance hop."""

    arrived_at: datetime
    remaining: int
    hop: int
    origin_path: tuple[str, ...]


@dataclass(slots=True)
class _NodeState:
    first_taint_at: datetime
    lots: list[TaintLot] = field(default_factory=list)
    exits: list[tuple[DebitRecord, int]] = field(default_factory=list)
    debits_fetched_until: datetime | None = None
    seen_debit_ids: set[UUID] = field(default_factory=set)


@dataclass(frozen=True, slots=True)
class TraceEdge:
    """Propagated taint edge recorded for summary & graph visualisation."""

    source: AccountKey
    target: AccountKey
    amount_paise: int
    at: datetime
    hop: int
    rail: PaymentRail
    rrn: str | None


@dataclass(frozen=True, slots=True)
class TraceRecommendation:
    """Ranked actionable hold candidate above SOP minimum threshold."""

    account: AccountKey
    hop: int
    tainted_paise: int
    recoverable_paise: int
    first_arrival_at: datetime
    rank: int


@dataclass(frozen=True, slots=True)
class TraceResult:
    """Exact paise-conserving output of golden-hour trace execution."""

    recommendations: tuple[TraceRecommendation, ...]
    edges: tuple[TraceEdge, ...]
    visited_nodes: int
    total_seed_paise: int
    total_remaining_paise: int
    total_recoverable_paise: int
    exited_paise: int
    untraceable_paise: int
    dropped_paise: int
    truncated: bool


class NetworkLedger(Protocol):
    """Read-only network-scoped ledger view consumed by the pure taint tracer."""

    def debits(
        self,
        account: AccountKey,
        *,
        after: datetime,
        until: datetime,
        limit: int,
    ) -> Sequence[DebitRecord]:
        """Return completed debits for `account` in `[after, until]` ordered by timestamp."""
        ...

    def resolve_counterparty(self, debit: DebitRecord) -> AccountKey | None:
        """Resolve intra-consortium receiving account for `debit`, or None if outside consortium."""
        ...

    def current_balance(self, account: AccountKey) -> int:
        """Return current available balance in paise for `account`."""
        ...


@dataclass(frozen=True, slots=True)
class _CreditEvt:
    account: AccountKey
    amount_paise: int
    hop: int
    path: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _DebitEvt:
    account: AccountKey
    debit: DebitRecord


@dataclass(slots=True)
class _TraceState:
    now_utc: datetime
    strategy: TraceStrategy
    params: TraceParams
    ledger: NetworkLedger
    seq: count[int] = field(default_factory=count)
    events: list[tuple[datetime, int, int, _CreditEvt | _DebitEvt]] = field(default_factory=list)
    nodes: dict[AccountKey, _NodeState] = field(default_factory=dict)
    edges: list[TraceEdge] = field(default_factory=list)
    exited: int = 0
    untraceable: int = 0
    dropped: int = 0
    truncated: bool = False


def _take_from_lots(
    lots: list[TaintLot],
    moved: int,
    strategy: TraceStrategy,
) -> int:
    """Deduct `moved` paise from active lots; returns max contributing hop (>= 1)."""
    if moved <= 0 or not lots:
        return 1
    max_hop = 1
    if strategy is TraceStrategy.HAIRCUT:
        shares = largest_remainder_allocate(moved, [lot.remaining for lot in lots])
        for lot, share in zip(lots, shares, strict=True):
            if share > 0:
                max_hop = max(max_hop, lot.hop)
                lot.remaining -= share
        lots[:] = [lot for lot in lots if lot.remaining > 0]
        return max_hop

    remaining = moved
    ordered: Iterable[TaintLot] = reversed(lots) if strategy is TraceStrategy.LIFO else lots
    for lot in ordered:
        if remaining == 0:
            break
        take = min(remaining, lot.remaining)
        if take > 0:
            max_hop = max(max_hop, lot.hop)
            lot.remaining -= take
            remaining -= take
    lots[:] = [lot for lot in lots if lot.remaining > 0]
    return max_hop


def _enqueue_debits(
    state: _TraceState,
    *,
    account: AccountKey,
    node: _NodeState,
    after: datetime,
    horizon: datetime,
) -> None:
    if node.debits_fetched_until is not None and horizon <= node.debits_fetched_until:
        return
    fetch_from = max(after, node.debits_fetched_until) if node.debits_fetched_until else after
    limit = state.params.max_debits_per_node
    batch = list(state.ledger.debits(account, after=fetch_from, until=horizon, limit=limit))
    if len(batch) >= limit:
        # The ledger cut the page: later outflows exist but were not read. Say so, and only
        # mark the window fetched up to the last debit seen so a later pass resumes there.
        state.truncated = True
        node.debits_fetched_until = max(ensure_utc(d.at) for d in batch)
    else:
        node.debits_fetched_until = horizon
    for deb in batch:
        if deb.txn_id in node.seen_debit_ids:
            continue
        deb_at = ensure_utc(deb.at)
        if deb_at < after or deb_at > state.now_utc:
            continue
        node.seen_debit_ids.add(deb.txn_id)
        heappush(state.events, (deb_at, 1, next(state.seq), _DebitEvt(account=account, debit=deb)))


def _compute_moved_paise(*, strategy: TraceStrategy, tainted: int, debit: DebitRecord) -> int:
    bal_before = (
        debit.balance_after_paise + debit.amount_paise
        if debit.balance_after_paise is not None
        else max(tainted, debit.amount_paise)
    )
    if strategy is TraceStrategy.LIFO:
        return min(debit.amount_paise, tainted)
    if strategy is TraceStrategy.FIFO:
        untainted = max(0, bal_before - tainted)
        return min(tainted, max(0, debit.amount_paise - untainted))
    denom = max(bal_before, tainted, 1)
    return min(tainted, (debit.amount_paise * tainted) // denom)


def _handle_credit_event(state: _TraceState, ev_at: datetime, ev: _CreditEvt) -> None:
    node = state.nodes.get(ev.account)
    if node is None:
        if len(state.nodes) >= state.params.max_nodes:
            state.truncated = True
            state.untraceable += ev.amount_paise
            return
        node = _NodeState(first_taint_at=ev_at)
        state.nodes[ev.account] = node
    horizon = min(ev_at + state.params.window, state.now_utc)
    _enqueue_debits(state, account=ev.account, node=node, after=ev_at, horizon=horizon)
    node.lots.append(
        TaintLot(
            arrived_at=ev_at,
            remaining=ev.amount_paise,
            hop=ev.hop,
            origin_path=(*ev.path, ev.account.key),
        )
    )


def _handle_debit_event(state: _TraceState, ev: _DebitEvt) -> None:
    node = state.nodes[ev.account]
    deb = ev.debit
    tainted = sum(lot.remaining for lot in node.lots)
    if tainted <= 0 or deb.amount_paise <= 0:
        return
    moved = _compute_moved_paise(strategy=state.strategy, tainted=tainted, debit=deb)
    if moved <= 0:
        return
    src_hop = _take_from_lots(node.lots, moved, state.strategy)
    if moved < state.params.min_follow_paise:
        state.dropped += moved
        return
    if deb.rail in EXIT_RAILS:
        state.exited += moved
        node.exits.append((deb, moved))
        return
    cp = state.ledger.resolve_counterparty(deb)
    if cp is None or src_hop + 1 > state.params.max_hops:
        state.untraceable += moved
        return
    state.edges.append(
        TraceEdge(
            source=ev.account,
            target=cp,
            amount_paise=moved,
            at=deb.at,
            hop=src_hop + 1,
            rail=deb.rail,
            rrn=deb.rrn,
        )
    )
    heappush(
        state.events,
        (
            ensure_utc(deb.at),
            0,
            next(state.seq),
            _CreditEvt(account=cp, amount_paise=moved, hop=src_hop + 1, path=()),
        ),
    )


def _rank_recommendations(state: _TraceState) -> tuple[tuple[TraceRecommendation, ...], int, int]:
    raw_recs: list[TraceRecommendation] = []
    remaining_total = 0
    recoverable_total = 0
    for key, node in state.nodes.items():
        rem = sum(lot.remaining for lot in node.lots)
        remaining_total += rem
        if rem <= 0:
            continue
        recov = min(rem, max(0, state.ledger.current_balance(key)))
        recoverable_total += recov
        if recov >= state.params.min_hold_paise:
            raw_recs.append(
                TraceRecommendation(
                    account=key,
                    hop=min(lot.hop for lot in node.lots),
                    tainted_paise=rem,
                    recoverable_paise=recov,
                    first_arrival_at=node.first_taint_at,
                    rank=0,
                )
            )
    raw_recs.sort(key=lambda r: (-r.recoverable_paise, r.hop, r.first_arrival_at, str(r.account.account_id)))
    ranked = tuple(
        TraceRecommendation(
            account=r.account,
            hop=r.hop,
            tainted_paise=r.tainted_paise,
            recoverable_paise=r.recoverable_paise,
            first_arrival_at=r.first_arrival_at,
            rank=idx + 1,
        )
        for idx, r in enumerate(raw_recs)
    )
    return ranked, remaining_total, recoverable_total


def run_trace(
    seeds: Sequence[SeedCredit],
    *,
    strategy: TraceStrategy,
    params: TraceParams,
    ledger: NetworkLedger,
) -> TraceResult:
    """Execute S9.11 chronological event-driven taint propagation across bank accounts."""
    state = _TraceState(
        now_utc=ensure_utc(params.now),
        strategy=strategy,
        params=params,
        ledger=ledger,
    )
    total_seed = 0
    for s in seeds:
        if s.amount_paise <= 0:
            continue
        s_at = ensure_utc(s.at)
        if s_at > state.now_utc:
            continue
        total_seed += s.amount_paise
        heappush(
            state.events,
            (
                s_at,
                0,
                next(state.seq),
                _CreditEvt(account=s.account, amount_paise=s.amount_paise, hop=1, path=()),
            ),
        )

    while state.events:
        ev_at, _, _, ev = heappop(state.events)
        if isinstance(ev, _CreditEvt):
            _handle_credit_event(state, ev_at, ev)
        else:
            _handle_debit_event(state, ev)

    ranked, remaining_total, recoverable_total = _rank_recommendations(state)
    return TraceResult(
        recommendations=ranked,
        edges=tuple(state.edges),
        visited_nodes=len(state.nodes),
        total_seed_paise=total_seed,
        total_remaining_paise=remaining_total,
        total_recoverable_paise=recoverable_total,
        exited_paise=state.exited,
        untraceable_paise=state.untraceable,
        dropped_paise=state.dropped,
        truncated=state.truncated,
    )


def summarize_graph_edges(edges: Iterable[TraceEdge]) -> list[dict[str, object]]:
    """Serialize trace edges into compact JSON-safe dicts for summary storage."""
    return [
        {
            "from_tenant_id": str(e.source.tenant_id),
            "from_account_id": str(e.source.account_id),
            "to_tenant_id": str(e.target.tenant_id),
            "to_account_id": str(e.target.account_id),
            "amount_paise": e.amount_paise,
            "at": ensure_utc(e.at).isoformat(),
            "hop": e.hop,
            "rail": e.rail.value,
            "rrn": e.rrn,
        }
        for e in edges
    ]
