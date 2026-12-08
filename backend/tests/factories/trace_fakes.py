"""In-memory TraceRepository for Phase B10 unit and API tests."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from prahari.adapters.config_files import default_sop_config
from prahari.core.errors import ConflictError, InvalidStateTransitionError, NotFoundError
from prahari.core.ids import new_id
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
    TxnDirection,
)
from prahari.domain.holds import HoldEligibilityInput, compute_effective_amount_paise
from prahari.domain.trace import AccountKey, DebitRecord, SeedCredit, TraceParams, run_trace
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


class _MemLedger:
    def __init__(self, repo: InMemoryTraceRepository) -> None:
        self._r = repo

    def debits(
        self,
        account: AccountKey,
        *,
        after: datetime,
        until: datetime,
        limit: int,
    ) -> list[DebitRecord]:
        out: list[DebitRecord] = []
        for t in self._r.txns:
            if (
                t["tenant_id"] == account.tenant_id
                and t["account_id"] == account.account_id
                and t["direction"] == TxnDirection.DEBIT
                and after <= t["occurred_at"] <= until
            ):
                out.append(
                    DebitRecord(
                        txn_id=t["id"],
                        account=account,
                        at=t["occurred_at"],
                        amount_paise=t["amount_paise"],
                        rail=t["rail"],
                        balance_after_paise=t.get("balance_after_paise"),
                        rrn=t.get("rrn"),
                    )
                )
        out.sort(key=lambda d: (d.at, d.txn_id))
        return out[:limit]

    def resolve_counterparty(self, debit: DebitRecord) -> AccountKey | None:
        if not debit.rrn:
            return None
        for t in self._r.txns:
            if t.get("rrn") == debit.rrn and t["direction"] == TxnDirection.CREDIT:
                return AccountKey(tenant_id=t["tenant_id"], account_id=t["account_id"])
        return None

    def current_balance(self, account: AccountKey) -> int:
        acct = self._r.accounts.get((account.tenant_id, account.account_id))
        return int(acct["balance_paise"]) if acct else 0


class InMemoryTraceRepository:
    """In-memory fake implementing `TraceRepository` with cross-bank trace and tenant isolation."""

    def __init__(self) -> None:
        self.customers: dict[tuple[UUID, str], UUID] = {}
        self.accounts: dict[tuple[UUID, UUID], dict[str, Any]] = {}
        self.txns: list[dict[str, Any]] = []
        self.complaints: dict[tuple[UUID, UUID], ComplaintRecord] = {}
        self.complaint_refs: set[tuple[UUID, str]] = set()
        self.traces: dict[UUID, TraceRecord] = {}
        self.recommendations: dict[UUID, TraceRecommendationRecord] = {}
        self.created_holds: dict[UUID, dict[str, Any]] = {}

    def seed_customer(self, tenant_id: UUID, customer_ref: str, customer_id: UUID | None = None) -> UUID:
        cid = customer_id or new_id()
        self.customers[(tenant_id, customer_ref)] = cid
        return cid

    def seed_account(
        self,
        *,
        tenant_id: UUID,
        account_id: UUID,
        bank_code: str,
        balance_paise: int,
    ) -> None:
        self.accounts[(tenant_id, account_id)] = {
            "id": account_id,
            "tenant_id": tenant_id,
            "bank_code": bank_code,
            "balance_paise": balance_paise,
            "account_type": AccountType.INDIVIDUAL,
            "status": AccountStatus.ACTIVE,
        }

    def seed_txn(  # noqa: PLR0913
        self,
        *,
        tenant_id: UUID,
        account_id: UUID,
        direction: TxnDirection,
        amount_paise: int,
        occurred_at: datetime,
        rrn: str | None,
        rail: PaymentRail = PaymentRail.UPI,
        balance_after_paise: int | None = None,
        counterparty_bank_code: str | None = None,
    ) -> UUID:
        tid = new_id()
        self.txns.append(
            {
                "id": tid,
                "tenant_id": tenant_id,
                "account_id": account_id,
                "direction": direction,
                "amount_paise": amount_paise,
                "occurred_at": occurred_at,
                "rrn": rrn,
                "rail": rail,
                "balance_after_paise": balance_after_paise,
                "txn_ref": f"TXN-{tid.hex[:8]}",
                "counterparty_bank_code": counterparty_bank_code,
            }
        )
        return tid

    async def create_complaint(self, cmd: CreateComplaintCmd) -> tuple[ComplaintRecord, TraceRecord]:
        tid = cmd.actor.tenant_id
        cust_id = self.customers.get((tid, cmd.customer_ref))
        if cust_id is None:
            msg = "Customer not found"
            raise NotFoundError(msg)
        if (tid, cmd.complaint_ref) in self.complaint_refs:
            msg = f"Duplicate complaint_ref {cmd.complaint_ref!r}"
            raise ConflictError(msg)
        self.complaint_refs.add((tid, cmd.complaint_ref))
        cid = new_id()
        comp = ComplaintRecord(
            id=cid,
            tenant_id=tid,
            complaint_ref=cmd.complaint_ref,
            customer_id=cust_id,
            reported_at=cmd.reported_at,
            total_amount_paise=cmd.total_amount_paise,
            txn_rrns=cmd.txn_rrns,
            status=ComplaintStatus.RECEIVED,
            created_at=cmd.now,
        )
        self.complaints[(tid, cid)] = comp
        trace_id = new_id()
        tr = TraceRecord(
            id=trace_id,
            complaint_id=cid,
            requested_by_tenant_id=tid,
            strategy=cmd.strategy,
            params={"txn_rrns": list(cmd.txn_rrns)},
            status=TraceStatus.QUEUED,
            started_at=None,
            finished_at=None,
            truncated=False,
            total_seed_paise=None,
            total_recoverable_paise=None,
            total_exited_paise=None,
            total_untraceable_paise=None,
            summary=None,
        )
        self.traces[trace_id] = tr
        return comp, tr

    async def execute_trace(self, *, trace_id: UUID, now: datetime) -> TraceRecord:
        tr = self.traces.get(trace_id)
        if tr is None:
            msg = "Trace not found"
            raise NotFoundError(msg)
        rrns = set(tr.params.get("txn_rrns", []))
        seeds = [
            SeedCredit(
                account=AccountKey(tenant_id=t["tenant_id"], account_id=t["account_id"]),
                amount_paise=t["amount_paise"],
                at=t["occurred_at"],
                rrn=t.get("rrn"),
                txn_id=t["id"],
            )
            for t in self.txns
            if t.get("rrn") in rrns and t["direction"] == TxnDirection.CREDIT
        ]
        res = run_trace(
            seeds,
            strategy=tr.strategy,
            params=TraceParams(now=now, window=timedelta(hours=72)),
            ledger=_MemLedger(self),
        )
        for rec in res.recommendations:
            rid = new_id()
            self.recommendations[rid] = TraceRecommendationRecord(
                id=rid,
                trace_id=trace_id,
                tenant_id=rec.account.tenant_id,
                account_id=rec.account.account_id,
                hop=rec.hop,
                tainted_paise=rec.tainted_paise,
                recoverable_paise=rec.recoverable_paise,
                first_arrival_at=rec.first_arrival_at,
                rank=rec.rank,
                status=RecommendationStatus.PENDING,
                hold_id=None,
                created_at=now,
            )
        done = TraceRecord(
            id=trace_id,
            complaint_id=tr.complaint_id,
            requested_by_tenant_id=tr.requested_by_tenant_id,
            strategy=tr.strategy,
            params=tr.params,
            status=TraceStatus.DONE,
            started_at=now,
            finished_at=now,
            truncated=res.truncated,
            total_seed_paise=res.total_seed_paise,
            total_recoverable_paise=res.total_recoverable_paise,
            total_exited_paise=res.exited_paise,
            total_untraceable_paise=res.untraceable_paise,
            summary={"nodes_visited": res.visited_nodes, "recommendations_count": len(res.recommendations)},
        )
        self.traces[trace_id] = done
        return done

    async def get_trace(self, *, tenant_id: UUID, trace_id: UUID) -> TraceRecord | None:
        tr = self.traces.get(trace_id)
        if tr is None or tr.requested_by_tenant_id != tenant_id:
            return None
        return tr

    async def list_traces(
        self,
        *,
        tenant_id: UUID,
        status: TraceStatus | None,
        limit: int,
    ) -> list[TraceRecord]:
        rows = [
            tr
            for tr in self.traces.values()
            if tr.requested_by_tenant_id == tenant_id and (status is None or tr.status is status)
        ]
        rows.sort(key=lambda tr: tr.id, reverse=True)
        return rows[:limit]

    async def list_recommendations(
        self,
        *,
        tenant_id: UUID,
        trace_id: UUID,
    ) -> list[TraceRecommendationRecord]:
        out = [
            r for r in self.recommendations.values() if r.trace_id == trace_id and r.tenant_id == tenant_id
        ]
        out.sort(key=lambda r: r.rank)
        return out

    async def accept_recommendation(
        self,
        *,
        actor: TraceActor,
        rec_id: UUID,
        now: datetime,
    ) -> tuple[TraceRecommendationRecord, UUID]:
        rec = self.recommendations.get(rec_id)
        if rec is None or rec.tenant_id != actor.tenant_id:
            msg = "Trace recommendation not found"
            raise NotFoundError(msg)
        if rec.status is not RecommendationStatus.PENDING:
            msg = f"Recommendation already in status {rec.status}"
            raise InvalidStateTransitionError(msg)
        acct = self.accounts[(actor.tenant_id, rec.account_id)]
        cfg = default_sop_config()
        eff = compute_effective_amount_paise(
            HoldEligibilityInput(
                scope=HoldScope.AMOUNT,
                requested_amount_paise=rec.recoverable_paise,
                account_balance_paise=acct["balance_paise"],
                account_type=acct["account_type"],
                account_status=acct["status"],
                justification=None,
                existing_active_account_hold=False,
            ),
            cfg,
        )
        hold_id = new_id()
        self.created_holds[hold_id] = {
            "id": hold_id,
            "tenant_id": actor.tenant_id,
            "account_id": rec.account_id,
            "amount_paise": eff,
            "basis": HoldBasis.SUSPECTED_MULE_TRANSACTION,
            "state": HoldState.PROPOSED,
            "created_at": now,
        }
        upd = TraceRecommendationRecord(
            id=rec.id,
            trace_id=rec.trace_id,
            tenant_id=rec.tenant_id,
            account_id=rec.account_id,
            hop=rec.hop,
            tainted_paise=rec.tainted_paise,
            recoverable_paise=rec.recoverable_paise,
            first_arrival_at=rec.first_arrival_at,
            rank=rec.rank,
            status=RecommendationStatus.ACCEPTED,
            hold_id=hold_id,
            created_at=rec.created_at,
        )
        self.recommendations[rec_id] = upd
        return upd, hold_id

    async def reject_recommendation(
        self,
        *,
        actor: TraceActor,
        rec_id: UUID,
        reason: str,
        now: datetime,
    ) -> TraceRecommendationRecord:
        _ = (reason, now)
        rec = self.recommendations.get(rec_id)
        if rec is None or rec.tenant_id != actor.tenant_id:
            msg = "Trace recommendation not found"
            raise NotFoundError(msg)
        if rec.status is not RecommendationStatus.PENDING:
            msg = f"Recommendation already in status {rec.status}"
            raise InvalidStateTransitionError(msg)
        upd = TraceRecommendationRecord(
            id=rec.id,
            trace_id=rec.trace_id,
            tenant_id=rec.tenant_id,
            account_id=rec.account_id,
            hop=rec.hop,
            tainted_paise=rec.tainted_paise,
            recoverable_paise=rec.recoverable_paise,
            first_arrival_at=rec.first_arrival_at,
            rank=rec.rank,
            status=RecommendationStatus.REJECTED,
            hold_id=rec.hold_id,
            created_at=rec.created_at,
        )
        self.recommendations[rec_id] = upd
        return upd

    async def get_account_neighbourhood(
        self,
        *,
        tenant_id: UUID,
        account_id: UUID,
        hops: int,
        since: datetime | None,
    ) -> AccountNeighbourhood | None:
        acct = self.accounts.get((tenant_id, account_id))
        if acct is None:
            return None
        nodes: dict[str, GraphNode] = {
            str(account_id): GraphNode(
                id=str(account_id),
                account_id=account_id,
                bank_code=acct["bank_code"],
                is_root=True,
            )
        }
        edges: list[GraphEdge] = []
        for t in self.txns:
            if t["tenant_id"] != tenant_id or t["account_id"] != account_id:
                continue
            if since is not None and t["occurred_at"] < since:
                continue
            cp = f"ext:{t.get('counterparty_bank_code') or 'EXT'}:{str(t['id'])[:6]}"
            if cp not in nodes:
                nodes[cp] = GraphNode(
                    id=cp,
                    account_id=None,
                    bank_code=t.get("counterparty_bank_code"),
                    is_external=True,
                )
            src = str(account_id) if t["direction"] == TxnDirection.DEBIT else cp
            dst = cp if t["direction"] == TxnDirection.DEBIT else str(account_id)
            edges.append(
                GraphEdge(
                    txn_id=t["id"],
                    source=src,
                    target=dst,
                    amount_paise=t["amount_paise"],
                    rail=t["rail"],
                    direction=t["direction"].value,
                    rrn=t.get("rrn"),
                    occurred_at=t["occurred_at"],
                )
            )
        return AccountNeighbourhood(
            root_account_id=account_id,
            hops=hops,
            nodes=tuple(nodes.values()),
            edges=tuple(edges),
            truncated=False,
        )
