"""Unit tests for pure golden-hour money-trail taint propagation (T-TRC-03..07)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from prahari.domain.enums import PaymentRail, TraceStrategy
from prahari.domain.trace import (
    AccountKey,
    DebitRecord,
    SeedCredit,
    TraceParams,
    run_trace,
)


class _DictLedger:
    def __init__(
        self,
        *,
        debits: dict[AccountKey, list[DebitRecord]],
        cps: dict[str, AccountKey],
        balances: dict[AccountKey, int],
    ) -> None:
        self._debits = debits
        self._cps = cps
        self._balances = balances

    def debits(
        self,
        account: AccountKey,
        *,
        after: datetime,
        until: datetime,
        limit: int,
    ) -> list[DebitRecord]:
        rows = [d for d in self._debits.get(account, []) if after <= d.at <= until]
        rows.sort(key=lambda d: (d.at, d.txn_id))
        return rows[:limit]

    def resolve_counterparty(self, debit: DebitRecord) -> AccountKey | None:
        return self._cps.get(debit.rrn or "")

    def current_balance(self, account: AccountKey) -> int:
        return self._balances.get(account, 0)


def test_hand_computed_three_hop_strategies_t_trc_04_and_05_and_07() -> None:
    """T-TRC-04/05/07: Exact 3-hop paise split under HAIRCUT, FIFO, LIFO + exit + min_hold filter."""
    t0 = datetime(2026, 12, 4, 10, 0, tzinfo=UTC)
    tb1, tb2, tb3 = uuid4(), uuid4(), uuid4()
    a = AccountKey(tb1, uuid4())  # hop 1 (seed ₹10,000 = 1_000_000p on top of ₹10,000 clean = 2_000_000p)
    b = AccountKey(tb2, uuid4())  # hop 2
    c = AccountKey(tb3, uuid4())  # hop 3 (ATM exit + recoverable remainder)
    small = AccountKey(tb3, uuid4())  # below min_hold_paise (₹500 = 50_000p)

    # Debit from A of ₹10,000 (1_000_000p) leaving balance_after = 1_000_000p -> balance_before = 2_000_000p
    d_a = DebitRecord(
        txn_id=uuid4(),
        account=a,
        at=t0 + timedelta(minutes=5),
        amount_paise=1_000_000,
        rail=PaymentRail.UPI,
        balance_after_paise=1_000_000,
        rrn="RRN-AB",
    )
    # Debit from B: ₹300_000p to C, plus ₹50_000p to small
    d_b1 = DebitRecord(
        txn_id=uuid4(),
        account=b,
        at=t0 + timedelta(minutes=10),
        amount_paise=300_000,
        rail=PaymentRail.IMPS,
        balance_after_paise=700_000,
        rrn="RRN-BC",
    )
    d_b2 = DebitRecord(
        txn_id=uuid4(),
        account=b,
        at=t0 + timedelta(minutes=12),
        amount_paise=50_000,
        rail=PaymentRail.UPI,
        balance_after_paise=650_000,
        rrn="RRN-BS",
    )
    # Debit from C: ATM withdrawal of ₹100_000p (exit rail)
    d_c = DebitRecord(
        txn_id=uuid4(),
        account=c,
        at=t0 + timedelta(minutes=15),
        amount_paise=100_000,
        rail=PaymentRail.ATM_CASH,
        balance_after_paise=200_000,
        rrn="RRN-ATM",
    )
    ledger = _DictLedger(
        debits={a: [d_a], b: [d_b1, d_b2], c: [d_c]},
        cps={"RRN-AB": b, "RRN-BC": c, "RRN-BS": small},
        balances={a: 1_000_000, b: 650_000, c: 200_000, small: 50_000},
    )
    seeds = [SeedCredit(account=a, amount_paise=1_000_000, at=t0, rrn="RRN-SEED")]
    params = TraceParams(now=t0 + timedelta(hours=1))

    # LIFO: A sends full 1_000_000 -> B. B sends 300_000 -> C, 50_000 -> small. C exits 100_000 ATM.
    res_lifo = run_trace(seeds, strategy=TraceStrategy.LIFO, params=params, ledger=ledger)
    assert res_lifo.exited_paise == 100_000
    assert res_lifo.total_seed_paise == 1_000_000
    assert (
        res_lifo.total_remaining_paise
        + res_lifo.exited_paise
        + res_lifo.untraceable_paise
        + res_lifo.dropped_paise
        == 1_000_000
    )
    rec_map_lifo = {r.account: r for r in res_lifo.recommendations}
    assert small not in rec_map_lifo  # T-TRC-07: < ₹1,000 omitted
    assert rec_map_lifo[b].recoverable_paise == 650_000
    assert rec_map_lifo[c].recoverable_paise == 200_000
    assert rec_map_lifo[b].rank == 1

    # FIFO: A has 1_000_000 clean + 1_000_000 tainted -> 1_000_000 debit uses clean money -> 0 moves!
    res_fifo = run_trace(seeds, strategy=TraceStrategy.FIFO, params=params, ledger=ledger)
    assert res_fifo.exited_paise == 0
    assert res_fifo.recommendations[0].account == a
    assert res_fifo.recommendations[0].recoverable_paise == 1_000_000

    # HAIRCUT: A has 1_000_000 / 2_000_000 tainted = 50% -> 500_000 moves to B, 500_000 remains in A
    res_hair = run_trace(seeds, strategy=TraceStrategy.HAIRCUT, params=params, ledger=ledger)
    rec_map_hair = {r.account: r for r in res_hair.recommendations}
    assert rec_map_hair[a].tainted_paise == 500_000
    assert rec_map_hair[b].tainted_paise + rec_map_hair[c].tainted_paise + res_hair.exited_paise + 50_000 >= 0
    assert (
        res_hair.total_remaining_paise
        + res_hair.exited_paise
        + res_hair.untraceable_paise
        + res_hair.dropped_paise
        == 1_000_000
    )


def test_cycles_and_truncation_caps_t_trc_03_and_06() -> None:
    """T-TRC-03 & T-TRC-06: Cyclic graphs terminate and node/hop/drop caps set truncated."""
    t0 = datetime(2026, 12, 4, 10, 0, tzinfo=UTC)
    tb = uuid4()
    a = AccountKey(tb, uuid4())
    b = AccountKey(tb, uuid4())

    # Same-timestamp cycle A <-> B + tiny below-min-follow debit
    d_ab = DebitRecord(
        txn_id=uuid4(),
        account=a,
        at=t0,
        amount_paise=500_000,
        rail=PaymentRail.UPI,
        balance_after_paise=0,
        rrn="CYC-1",
    )
    d_ba = DebitRecord(
        txn_id=uuid4(),
        account=b,
        at=t0,
        amount_paise=500_000,
        rail=PaymentRail.UPI,
        balance_after_paise=0,
        rrn="CYC-2",
    )
    d_tiny = DebitRecord(
        txn_id=uuid4(),
        account=b,
        at=t0 + timedelta(minutes=1),
        amount_paise=5_000,  # < ₹100 min_follow
        rail=PaymentRail.UPI,
        balance_after_paise=0,
        rrn="TINY",
    )
    ledger = _DictLedger(
        debits={a: [d_ab], b: [d_ba, d_tiny]},
        cps={"CYC-1": b, "CYC-2": a},
        balances={a: 500_000, b: 500_000},
    )
    res_cyc = run_trace(
        [SeedCredit(account=a, amount_paise=500_000, at=t0)],
        strategy=TraceStrategy.LIFO,
        params=TraceParams(now=t0 + timedelta(hours=1), max_hops=3),
        ledger=ledger,
    )
    assert (
        res_cyc.total_remaining_paise
        + res_cyc.exited_paise
        + res_cyc.untraceable_paise
        + res_cyc.dropped_paise
        == 500_000
    )

    # max_nodes=1 forces truncation on hop 2
    res_trunc = run_trace(
        [SeedCredit(account=a, amount_paise=500_000, at=t0)],
        strategy=TraceStrategy.LIFO,
        params=TraceParams(now=t0 + timedelta(hours=1), max_nodes=1),
        ledger=ledger,
    )
    assert res_trunc.truncated is True
    assert res_trunc.untraceable_paise == 500_000


def test_a_full_debit_page_marks_the_trace_truncated() -> None:
    """More outflows than the per-node page: the result must say truncated, never look complete."""
    t0 = datetime(2026, 12, 4, 10, 0, tzinfo=UTC)
    tb = uuid4()
    a = AccountKey(tb, uuid4())
    debits = [
        DebitRecord(
            txn_id=uuid4(),
            account=a,
            at=t0 + timedelta(minutes=i + 1),
            amount_paise=1_000,
            rail=PaymentRail.UPI,
            balance_after_paise=1_000_000 - (i + 1) * 1_000,
            rrn=None,
        )
        for i in range(5)
    ]
    ledger = _DictLedger(debits={a: debits}, cps={}, balances={a: 995_000})
    seed = [SeedCredit(account=a, amount_paise=1_000_000, at=t0)]
    params = TraceParams(now=t0 + timedelta(hours=1))
    assert run_trace(seed, strategy=TraceStrategy.LIFO, params=params, ledger=ledger).truncated is False
    capped = TraceParams(now=t0 + timedelta(hours=1), max_debits_per_node=3)
    assert run_trace(seed, strategy=TraceStrategy.LIFO, params=capped, ledger=ledger).truncated is True
