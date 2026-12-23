"""Postgres SQLAlchemy Core implementation of TraceRepository and network-scoped ledger."""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Sequence
from datetime import datetime
from time import perf_counter
from typing import Any
from uuid import UUID

from sqlalchemy import and_, insert, select, text, tuple_, update
from sqlalchemy.ext.asyncio import AsyncEngine

from prahari.adapters.config_files import default_sop_config
from prahari.adapters.db import tables
from prahari.adapters.db.audit import AuditWriteInput, append_audit_entry
from prahari.adapters.db.uow import network_tx, tenant_tx
from prahari.core.crypto import AesGcmKeyring
from prahari.core.errors import InvalidStateTransitionError, NotFoundError
from prahari.core.ids import new_id
from prahari.core.metrics import TRACE_DURATION_SECONDS
from prahari.core.timeutil import ensure_utc
from prahari.domain.enums import (
    AccountStatus,
    AccountType,
    ComplaintStatus,
    HoldBasis,
    HoldScope,
    HoldState,
    PaymentRail,
    RecommendationStatus,
    TraceStatus,
    TraceStrategy,
    TxnDirection,
    TxnStatus,
)
from prahari.domain.holds import HoldEligibilityInput, compute_effective_amount_paise
from prahari.domain.sop_config import SopConfig
from prahari.domain.trace import (
    AccountKey,
    DebitRecord,
    SeedCredit,
    TraceParams,
    run_trace,
    summarize_graph_edges,
)
from prahari.ports.trace import (
    AccountNeighbourhood,
    ComplaintRecord,
    CreateComplaintCmd,
    GraphEdge,
    GraphNode,
    TraceActor,
    TraceRecommendationRecord,
    TraceRecord,
)

_MAX_GRAPH_NODES = 200
# Hard ceiling on transaction rows prefetched for one trace; beyond it the trace is marked
# truncated instead of loading an unbounded slice of the network ledger into memory.
_MAX_TRACE_PREFETCH_ROWS = 50_000
_MAX_GRAPH_EDGES = 400


class _PrefetchedNetworkLedger:
    """In-memory snapshot constructed asynchronously inside `network_tx` for pure CPU trace."""

    def __init__(
        self,
        *,
        debits_by_account: dict[tuple[UUID, UUID], list[DebitRecord]],
        counterparties_by_txn: dict[UUID, AccountKey],
        balances: dict[tuple[UUID, UUID], int],
    ) -> None:
        self._debits = debits_by_account
        self._cps = counterparties_by_txn
        self._balances = balances

    def debits(
        self,
        account: AccountKey,
        *,
        after: datetime,
        until: datetime,
        limit: int,
    ) -> Sequence[DebitRecord]:
        rows = self._debits.get((account.tenant_id, account.account_id), [])
        matched = [d for d in rows if after <= ensure_utc(d.at) <= until]
        return matched[:limit]

    def resolve_counterparty(self, debit: DebitRecord) -> AccountKey | None:
        return self._cps.get(debit.txn_id)

    def current_balance(self, account: AccountKey) -> int:
        return self._balances.get((account.tenant_id, account.account_id), 0)


class PostgresTraceRepository:
    """SQLAlchemy Core repository for complaints, golden-hour traces, hold recommendations, and graphs."""

    def __init__(
        self,
        engine: AsyncEngine,
        *,
        keyring: AesGcmKeyring,
        sop_config: SopConfig | None = None,
    ) -> None:
        self._engine = engine
        self._keyring = keyring
        self._cfg = sop_config or default_sop_config()

    async def create_complaint(self, cmd: CreateComplaintCmd) -> tuple[ComplaintRecord, TraceRecord]:
        at = ensure_utc(cmd.now)
        async with tenant_tx(self._engine, cmd.actor.tenant_id) as conn:
            cust = (
                await conn.execute(
                    select(tables.customers.c.id).where(
                        tables.customers.c.tenant_id == cmd.actor.tenant_id,
                        tables.customers.c.external_ref == cmd.customer_ref,
                    )
                )
            ).first()
            if cust is None:
                msg = "Customer not found"
                raise NotFoundError(msg)

            complaint_id = new_id()
            trace_id = new_id()
            aad = str(cmd.actor.tenant_id).encode("utf-8")
            narrative_enc = self._keyring.encrypt(cmd.narrative, aad=aad) if cmd.narrative else None
            comp_row = (
                await conn.execute(
                    insert(tables.complaints)
                    .values(
                        id=complaint_id,
                        tenant_id=cmd.actor.tenant_id,
                        complaint_ref=cmd.complaint_ref,
                        customer_id=cust.id,
                        reported_at=ensure_utc(cmd.reported_at),
                        total_amount_paise=cmd.total_amount_paise,
                        txn_rrns=list(cmd.txn_rrns),
                        narrative_enc=narrative_enc,
                        status=ComplaintStatus.RECEIVED.value,
                        created_at=at,
                    )
                    .returning(tables.complaints)
                )
            ).one()
            trace_row = (
                await conn.execute(
                    insert(tables.traces)
                    .values(
                        id=trace_id,
                        complaint_id=complaint_id,
                        requested_by_tenant_id=cmd.actor.tenant_id,
                        strategy=cmd.strategy.value,
                        params={
                            "window_hours": 72,
                            "max_hops": 6,
                            "max_nodes": 500,
                            "min_follow_paise": 10_000,
                            "min_hold_paise": self._cfg.min_amount_paise,
                        },
                        status=TraceStatus.QUEUED.value,
                        truncated=False,
                    )
                    .returning(tables.traces)
                )
            ).one()
            await conn.execute(
                insert(tables.outbox).values(
                    id=new_id(),
                    tenant_id=cmd.actor.tenant_id,
                    topic="complaint.received",
                    payload={
                        "complaint_id": str(complaint_id),
                        "trace_id": str(trace_id),
                        "strategy": cmd.strategy.value,
                    },
                    occurred_at=at,
                    attempts=0,
                )
            )
            await append_audit_entry(
                conn,
                AuditWriteInput(
                    tenant_id=cmd.actor.tenant_id,
                    occurred_at=at,
                    actor_type=cmd.actor.actor_type,
                    actor_id=cmd.actor.actor_id,
                    action="complaint.created",
                    entity_type="COMPLAINT",
                    entity_id=str(complaint_id),
                    request_id=cmd.actor.request_id,
                    payload={"trace_id": str(trace_id), "strategy": cmd.strategy.value},
                ),
            )
            return _row_to_complaint(comp_row), _row_to_trace(trace_row)

    async def execute_trace(self, *, trace_id: UUID, now: datetime) -> TraceRecord:
        now_utc = ensure_utc(now)
        async with network_tx(self._engine) as conn:
            # Row lock serialises duplicate deliveries of the same trace job; a trace that
            # already finished is returned as-is so a retried job never writes a second set
            # of recommendations.
            tr = (
                await conn.execute(
                    select(tables.traces).where(tables.traces.c.id == trace_id).with_for_update()
                )
            ).first()
            if tr is None:
                msg = "Trace not found"
                raise NotFoundError(msg)
            if tr.status == TraceStatus.DONE.value:
                return _row_to_trace(tr)
            await conn.execute(
                text("select set_config('app.tenant_id', :tid, true)"),
                {"tid": str(tr.requested_by_tenant_id)},
            )
            comp = (
                await conn.execute(select(tables.complaints).where(tables.complaints.c.id == tr.complaint_id))
            ).one()

            await conn.execute(
                update(tables.traces)
                .where(tables.traces.c.id == trace_id)
                .values(status=TraceStatus.RUNNING.value, started_at=now_utc)
            )

            seed_rows = (
                await conn.execute(
                    select(tables.transactions)
                    .where(
                        tables.transactions.c.rrn.in_(list(comp.txn_rrns)),
                        tables.transactions.c.direction == TxnDirection.CREDIT.value,
                        tables.transactions.c.status == TxnStatus.COMPLETED.value,
                    )
                    .order_by(tables.transactions.c.occurred_at.asc())
                )
            ).all()

            seeds = [
                SeedCredit(
                    account=AccountKey(tenant_id=r.tenant_id, account_id=r.account_id),
                    amount_paise=int(r.amount_paise),
                    at=ensure_utc(r.occurred_at),
                    txn_id=r.id,
                    rrn=r.rrn,
                )
                for r in seed_rows
            ]

            params = TraceParams(now=now_utc, min_hold_paise=self._cfg.min_amount_paise)
            ledger, prefetch_truncated = await _prefetch_reachable_ledger(conn, seeds, params)
            started = perf_counter()
            result = await asyncio.to_thread(
                run_trace,
                seeds,
                strategy=TraceStrategy(tr.strategy),
                params=params,
                ledger=ledger,
            )

            TRACE_DURATION_SECONDS.observe(perf_counter() - started)
            for rec in result.recommendations:
                await conn.execute(
                    insert(tables.trace_recommendations).values(
                        id=new_id(),
                        trace_id=trace_id,
                        tenant_id=rec.account.tenant_id,
                        account_id=rec.account.account_id,
                        hop=rec.hop,
                        tainted_paise=rec.tainted_paise,
                        recoverable_paise=rec.recoverable_paise,
                        first_arrival_at=rec.first_arrival_at,
                        rank=rec.rank,
                        status=RecommendationStatus.PENDING.value,
                        hold_id=None,
                        created_at=now_utc,
                    )
                )

            summary = {
                "visited_nodes": result.visited_nodes,
                "dropped_paise": result.dropped_paise,
                "remaining_taint_paise": result.total_remaining_paise,
                "edges": summarize_graph_edges(result.edges),
            }
            upd = (
                await conn.execute(
                    update(tables.traces)
                    .where(tables.traces.c.id == trace_id)
                    .values(
                        status=TraceStatus.DONE.value,
                        finished_at=now_utc,
                        truncated=result.truncated or prefetch_truncated,
                        total_seed_paise=result.total_seed_paise,
                        total_recoverable_paise=result.total_recoverable_paise,
                        total_exited_paise=result.exited_paise,
                        total_untraceable_paise=result.untraceable_paise,
                        summary=summary,
                    )
                    .returning(tables.traces)
                )
            ).one()
            await conn.execute(
                update(tables.complaints)
                .where(tables.complaints.c.id == comp.id)
                .values(status=ComplaintStatus.TRACED.value)
            )
            await conn.execute(
                insert(tables.outbox).values(
                    id=new_id(),
                    tenant_id=tr.requested_by_tenant_id,
                    topic="trace.completed",
                    payload={"trace_id": str(trace_id), "complaint_id": str(comp.id)},
                    occurred_at=now_utc,
                    attempts=0,
                )
            )
            return _row_to_trace(upd)

    async def get_trace(self, *, tenant_id: UUID, trace_id: UUID) -> TraceRecord | None:
        async with tenant_tx(self._engine, tenant_id) as conn:
            row = (
                await conn.execute(
                    select(tables.traces).where(
                        tables.traces.c.requested_by_tenant_id == tenant_id,
                        tables.traces.c.id == trace_id,
                    )
                )
            ).first()
            return _row_to_trace(row) if row is not None else None

    async def list_traces(
        self,
        *,
        tenant_id: UUID,
        status: TraceStatus | None,
        limit: int,
    ) -> list[TraceRecord]:
        async with tenant_tx(self._engine, tenant_id) as conn:
            stmt = select(tables.traces).where(tables.traces.c.requested_by_tenant_id == tenant_id)
            if status is not None:
                stmt = stmt.where(tables.traces.c.status == status.value)
            stmt = stmt.order_by(tables.traces.c.id.desc()).limit(limit)
            rows = (await conn.execute(stmt)).all()
            return [_row_to_trace(r) for r in rows]

    async def list_recommendations(
        self,
        *,
        tenant_id: UUID,
        trace_id: UUID,
    ) -> list[TraceRecommendationRecord]:
        async with tenant_tx(self._engine, tenant_id) as conn:
            rows = (
                await conn.execute(
                    select(tables.trace_recommendations)
                    .where(
                        tables.trace_recommendations.c.tenant_id == tenant_id,
                        tables.trace_recommendations.c.trace_id == trace_id,
                    )
                    .order_by(tables.trace_recommendations.c.rank.asc())
                )
            ).all()
            return [_row_to_rec(r) for r in rows]

    async def accept_recommendation(
        self,
        *,
        actor: TraceActor,
        rec_id: UUID,
        now: datetime,
    ) -> tuple[TraceRecommendationRecord, UUID]:
        at_utc = ensure_utc(now)
        async with tenant_tx(self._engine, actor.tenant_id) as conn:
            cur = (
                await conn.execute(
                    select(tables.trace_recommendations)
                    .where(
                        tables.trace_recommendations.c.tenant_id == actor.tenant_id,
                        tables.trace_recommendations.c.id == rec_id,
                    )
                    # Accept/reject decide from this status; lock so two analysts cannot both
                    # act on the same PENDING recommendation (duplicate holds).
                    .with_for_update()
                )
            ).first()
            if cur is None:
                msg = "Trace recommendation not found"
                raise NotFoundError(msg)
            if cur.status != RecommendationStatus.PENDING.value:
                msg = f"Recommendation cannot be accepted from status {cur.status}"
                raise InvalidStateTransitionError(msg)

            acct = (
                await conn.execute(
                    select(tables.accounts).where(
                        tables.accounts.c.tenant_id == actor.tenant_id,
                        tables.accounts.c.id == cur.account_id,
                    )
                )
            ).one()
            effective_amt = compute_effective_amount_paise(
                HoldEligibilityInput(
                    scope=HoldScope.AMOUNT,
                    requested_amount_paise=int(cur.recoverable_paise),
                    account_balance_paise=int(acct.balance_paise),
                    account_type=AccountType(acct.account_type),
                    account_status=AccountStatus(acct.status),
                    justification=None,
                    existing_active_account_hold=False,
                ),
                self._cfg,
            )
            hold_id = new_id()
            await conn.execute(
                insert(tables.holds).values(
                    id=hold_id,
                    tenant_id=actor.tenant_id,
                    case_id=None,
                    account_id=cur.account_id,
                    scope=HoldScope.AMOUNT.value,
                    amount_paise=effective_amt,
                    basis=HoldBasis.SUSPECTED_MULE_TRANSACTION.value,
                    linked_txn_refs=[],
                    reason_codes=["TRACE_RECOMMENDATION"],
                    justification=f"Golden-hour trace recommendation {rec_id} (hop {cur.hop})",
                    state=HoldState.PROPOSED.value,
                    sop_version=self._cfg.sop_version,
                    proposed_by=actor.actor_id,
                    proposed_at=at_utc,
                    version=1,
                    created_at=at_utc,
                    updated_at=at_utc,
                )
            )
            await conn.execute(
                insert(tables.hold_events).values(
                    id=new_id(),
                    tenant_id=actor.tenant_id,
                    hold_id=hold_id,
                    from_state=None,
                    to_state=HoldState.PROPOSED.value,
                    event="hold.proposed",
                    actor_type=actor.actor_type.value,
                    actor_id=actor.actor_id,
                    effective_at=at_utc,
                    recorded_at=at_utc,
                    details={"recommendation_id": str(rec_id), "trace_id": str(cur.trace_id)},
                )
            )
            upd = (
                await conn.execute(
                    update(tables.trace_recommendations)
                    .where(
                        tables.trace_recommendations.c.tenant_id == actor.tenant_id,
                        tables.trace_recommendations.c.id == rec_id,
                    )
                    .values(status=RecommendationStatus.ACCEPTED.value, hold_id=hold_id)
                    .returning(tables.trace_recommendations)
                )
            ).one()
            await append_audit_entry(
                conn,
                AuditWriteInput(
                    tenant_id=actor.tenant_id,
                    occurred_at=at_utc,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="trace_recommendation.accepted",
                    entity_type="TRACE_RECOMMENDATION",
                    entity_id=str(rec_id),
                    request_id=actor.request_id,
                    payload={"hold_id": str(hold_id), "effective_amount_paise": effective_amt},
                ),
            )
            return _row_to_rec(upd), hold_id

    async def reject_recommendation(
        self,
        *,
        actor: TraceActor,
        rec_id: UUID,
        reason: str,
        now: datetime,
    ) -> TraceRecommendationRecord:
        at_utc = ensure_utc(now)
        async with tenant_tx(self._engine, actor.tenant_id) as conn:
            cur = (
                await conn.execute(
                    select(tables.trace_recommendations)
                    .where(
                        tables.trace_recommendations.c.tenant_id == actor.tenant_id,
                        tables.trace_recommendations.c.id == rec_id,
                    )
                    # Accept/reject decide from this status; lock so two analysts cannot both
                    # act on the same PENDING recommendation (duplicate holds).
                    .with_for_update()
                )
            ).first()
            if cur is None:
                msg = "Trace recommendation not found"
                raise NotFoundError(msg)
            if cur.status != RecommendationStatus.PENDING.value:
                msg = f"Recommendation cannot be rejected from status {cur.status}"
                raise InvalidStateTransitionError(msg)
            upd = (
                await conn.execute(
                    update(tables.trace_recommendations)
                    .where(
                        tables.trace_recommendations.c.tenant_id == actor.tenant_id,
                        tables.trace_recommendations.c.id == rec_id,
                    )
                    .values(status=RecommendationStatus.REJECTED.value)
                    .returning(tables.trace_recommendations)
                )
            ).one()
            await append_audit_entry(
                conn,
                AuditWriteInput(
                    tenant_id=actor.tenant_id,
                    occurred_at=at_utc,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="trace_recommendation.rejected",
                    entity_type="TRACE_RECOMMENDATION",
                    entity_id=str(rec_id),
                    request_id=actor.request_id,
                    payload={"reason": reason},
                ),
            )
            return _row_to_rec(upd)

    async def get_account_neighbourhood(
        self,
        *,
        tenant_id: UUID,
        account_id: UUID,
        hops: int,
        since: datetime | None,
    ) -> AccountNeighbourhood | None:
        async with tenant_tx(self._engine, tenant_id) as conn:
            root_acct = (
                await conn.execute(
                    select(tables.accounts.c.id, tables.accounts.c.ifsc).where(
                        tables.accounts.c.tenant_id == tenant_id,
                        tables.accounts.c.id == account_id,
                    )
                )
            ).first()
            if root_acct is None:
                return None

            bank_code: str | None = str(root_acct.ifsc)[:4] if root_acct.ifsc else None
            nodes: dict[str, GraphNode] = {
                str(account_id): GraphNode(
                    id=str(account_id),
                    account_id=account_id,
                    bank_code=bank_code,
                    is_root=True,
                    is_external=False,
                )
            }
            edges: list[GraphEdge] = []
            seen_edges: set[UUID] = set()
            visited_accounts: set[UUID] = {account_id}
            queue: deque[tuple[UUID, int]] = deque([(account_id, 0)])
            truncated = False

            while queue and not truncated:
                cur_aid, depth = queue.popleft()
                if depth >= hops:
                    continue
                conds: list[Any] = [
                    tables.transactions.c.tenant_id == tenant_id,
                    tables.transactions.c.account_id == cur_aid,
                ]
                if since is not None:
                    conds.append(tables.transactions.c.occurred_at >= ensure_utc(since))
                txns = (
                    await conn.execute(
                        select(tables.transactions)
                        .where(and_(*conds))
                        .order_by(tables.transactions.c.occurred_at.desc())
                        .limit(50)
                    )
                ).all()
                rrns = [str(r.rrn) for r in txns if r.rrn is not None]
                mate_map: dict[tuple[str, str], UUID] = {}
                if rrns:
                    mates = (
                        await conn.execute(
                            select(
                                tables.transactions.c.rrn,
                                tables.transactions.c.direction,
                                tables.transactions.c.account_id,
                            ).where(
                                tables.transactions.c.tenant_id == tenant_id,
                                tables.transactions.c.rrn.in_(rrns),
                                tables.transactions.c.account_id != cur_aid,
                            )
                        )
                    ).all()
                    for m in mates:
                        if m.rrn is not None:
                            mate_map[(str(m.rrn), str(m.direction))] = m.account_id

                for r in txns:
                    if len(edges) >= _MAX_GRAPH_EDGES or len(nodes) >= _MAX_GRAPH_NODES:
                        truncated = True
                        break
                    if r.id in seen_edges:
                        continue
                    seen_edges.add(r.id)
                    other_key = _resolve_other_node(
                        r,
                        mate_map,
                        depth,
                        (bank_code, nodes, visited_accounts, queue),
                    )
                    cur_key = str(cur_aid)
                    src, dst = (
                        (other_key, cur_key)
                        if r.direction == TxnDirection.CREDIT.value
                        else (cur_key, other_key)
                    )
                    edges.append(
                        GraphEdge(
                            txn_id=r.id,
                            source=src,
                            target=dst,
                            amount_paise=int(r.amount_paise),
                            rail=PaymentRail(r.rail),
                            direction=str(r.direction),
                            rrn=r.rrn,
                            occurred_at=ensure_utc(r.occurred_at),
                        )
                    )

            return AccountNeighbourhood(
                root_account_id=account_id,
                hops=hops,
                nodes=tuple(nodes.values()),
                edges=tuple(edges),
                truncated=truncated,
            )


def _resolve_other_node(
    r: Any,
    mate_map: dict[tuple[str, str], UUID],
    depth: int,
    state: tuple[str | None, dict[str, GraphNode], set[UUID], deque[tuple[UUID, int]]],
) -> str:
    bank_code, nodes, visited_accounts, queue = state
    other_dir = (
        TxnDirection.DEBIT.value if r.direction == TxnDirection.CREDIT.value else TxnDirection.CREDIT.value
    )
    mate_id = mate_map.get((str(r.rrn), other_dir)) if r.rrn is not None else None
    if mate_id is not None:
        other_key = str(mate_id)
        if other_key not in nodes:
            nodes[other_key] = GraphNode(
                id=other_key,
                account_id=mate_id,
                bank_code=bank_code,
                is_root=False,
                is_external=False,
            )
        if mate_id not in visited_accounts:
            visited_accounts.add(mate_id)
            queue.append((mate_id, depth + 1))
        return other_key

    ext_bank = r.counterparty_bank_code or "EXT"
    bidx_part = r.counterparty_bidx[:4].hex() if r.counterparty_bidx is not None else "anon"
    other_key = f"ext:{ext_bank}:{bidx_part}"
    if other_key not in nodes:
        nodes[other_key] = GraphNode(
            id=other_key,
            account_id=None,
            bank_code=ext_bank,
            is_root=False,
            is_external=True,
        )
    return other_key


def _row_to_complaint(r: Any) -> ComplaintRecord:
    return ComplaintRecord(
        id=r.id,
        tenant_id=r.tenant_id,
        complaint_ref=r.complaint_ref,
        customer_id=r.customer_id,
        reported_at=ensure_utc(r.reported_at),
        total_amount_paise=int(r.total_amount_paise),
        txn_rrns=tuple(r.txn_rrns or ()),
        status=ComplaintStatus(r.status),
        created_at=ensure_utc(r.created_at),
    )


def _row_to_trace(r: Any) -> TraceRecord:
    return TraceRecord(
        id=r.id,
        complaint_id=r.complaint_id,
        requested_by_tenant_id=r.requested_by_tenant_id,
        strategy=TraceStrategy(r.strategy),
        params=dict(r.params or {}),
        status=TraceStatus(r.status),
        started_at=ensure_utc(r.started_at) if r.started_at is not None else None,
        finished_at=ensure_utc(r.finished_at) if r.finished_at is not None else None,
        truncated=bool(r.truncated),
        total_seed_paise=int(r.total_seed_paise) if r.total_seed_paise is not None else None,
        total_recoverable_paise=(
            int(r.total_recoverable_paise) if r.total_recoverable_paise is not None else None
        ),
        total_exited_paise=int(r.total_exited_paise) if r.total_exited_paise is not None else None,
        total_untraceable_paise=(
            int(r.total_untraceable_paise) if r.total_untraceable_paise is not None else None
        ),
        summary=dict(r.summary) if r.summary is not None else None,
    )


def _row_to_rec(r: Any) -> TraceRecommendationRecord:
    return TraceRecommendationRecord(
        id=r.id,
        trace_id=r.trace_id,
        tenant_id=r.tenant_id,
        account_id=r.account_id,
        hop=int(r.hop),
        tainted_paise=int(r.tainted_paise),
        recoverable_paise=int(r.recoverable_paise),
        first_arrival_at=ensure_utc(r.first_arrival_at),
        rank=int(r.rank),
        status=RecommendationStatus(r.status),
        hold_id=r.hold_id,
        created_at=ensure_utc(r.created_at),
    )


async def _prefetch_reachable_ledger(
    conn: Any, seeds: Sequence[SeedCredit], params: TraceParams
) -> tuple[_PrefetchedNetworkLedger, bool]:
    """Load only the part of the network ledger the trace can reach.

    Expands hop by hop from the seed accounts: each round loads the completed debits of the
    current frontier inside the trace window, then the matching credits (by RRN) that name the
    next frontier. Stops at `max_hops`, `max_nodes`, or `_MAX_TRACE_PREFETCH_ROWS` rows; the
    second return value is True when a limit cut the expansion short.
    """
    if not seeds:
        return _PrefetchedNetworkLedger(debits_by_account={}, counterparties_by_txn={}, balances={}), False
    earliest = min(s.at for s in seeds)
    # Each hop may move funds up to `window` after they arrived (see domain.trace horizon), so
    # the reachable horizon is the latest seed plus one window per hop, capped at now.
    window_end = min(params.now, max(s.at for s in seeds) + params.window * (params.max_hops + 1))
    txns = tables.transactions.c
    debits_by_account: dict[tuple[UUID, UUID], list[DebitRecord]] = {}
    counterparties_by_txn: dict[UUID, AccountKey] = {}
    seen: set[tuple[UUID, UUID]] = {(s.account.tenant_id, s.account.account_id) for s in seeds}
    frontier = set(seen)
    rows_loaded = 0
    truncated = False
    for _hop in range(params.max_hops + 1):
        if not frontier:
            break
        remaining = _MAX_TRACE_PREFETCH_ROWS - rows_loaded
        debit_rows = (
            await conn.execute(
                select(
                    txns.id,
                    txns.tenant_id,
                    txns.account_id,
                    txns.occurred_at,
                    txns.amount_paise,
                    txns.rail,
                    txns.balance_after_paise,
                    txns.rrn,
                )
                .where(
                    tuple_(txns.tenant_id, txns.account_id).in_(sorted(frontier)),
                    txns.direction == TxnDirection.DEBIT.value,
                    txns.status == TxnStatus.COMPLETED.value,
                    txns.occurred_at >= earliest,
                    txns.occurred_at <= window_end,
                )
                .order_by(txns.occurred_at.asc())
                .limit(remaining + 1)
            )
        ).all()
        if len(debit_rows) > remaining:
            debit_rows = debit_rows[:remaining]
            truncated = True
        rows_loaded += len(debit_rows)
        for r in debit_rows:
            debits_by_account.setdefault((r.tenant_id, r.account_id), []).append(
                DebitRecord(
                    txn_id=r.id,
                    account=AccountKey(tenant_id=r.tenant_id, account_id=r.account_id),
                    at=ensure_utc(r.occurred_at),
                    amount_paise=int(r.amount_paise),
                    rail=PaymentRail(r.rail),
                    balance_after_paise=(
                        int(r.balance_after_paise) if r.balance_after_paise is not None else None
                    ),
                    rrn=r.rrn,
                )
            )
        debit_by_rrn = {str(r.rrn): r.id for r in debit_rows if r.rrn is not None}
        next_frontier: set[tuple[UUID, UUID]] = set()
        if debit_by_rrn:
            credit_rows = (
                await conn.execute(
                    select(txns.tenant_id, txns.account_id, txns.rrn).where(
                        txns.rrn.in_(sorted(debit_by_rrn)),
                        txns.direction == TxnDirection.CREDIT.value,
                        txns.status == TxnStatus.COMPLETED.value,
                        txns.occurred_at >= earliest,
                        txns.occurred_at <= window_end,
                    )
                )
            ).all()
            rows_loaded += len(credit_rows)
            for c in credit_rows:
                counterparties_by_txn[debit_by_rrn[str(c.rrn)]] = AccountKey(
                    tenant_id=c.tenant_id, account_id=c.account_id
                )
                key = (c.tenant_id, c.account_id)
                if key not in seen:
                    next_frontier.add(key)
        if truncated or rows_loaded >= _MAX_TRACE_PREFETCH_ROWS:
            truncated = True
            break
        if len(seen) + len(next_frontier) > params.max_nodes:
            truncated = True
            next_frontier = set(sorted(next_frontier)[: max(params.max_nodes - len(seen), 0)])
        seen |= next_frontier
        frontier = next_frontier
    acct = tables.accounts.c
    balances: dict[tuple[UUID, UUID], int] = {}
    if seen:
        acct_rows = (
            await conn.execute(
                select(acct.id, acct.tenant_id, acct.balance_paise).where(
                    tuple_(acct.tenant_id, acct.id).in_(sorted(seen))
                )
            )
        ).all()
        balances = {(r.tenant_id, r.id): int(r.balance_paise) for r in acct_rows}
    ledger = _PrefetchedNetworkLedger(
        debits_by_account=debits_by_account,
        counterparties_by_txn=counterparties_by_txn,
        balances=balances,
    )
    return ledger, truncated
