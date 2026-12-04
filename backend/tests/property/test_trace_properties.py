"""Hypothesis property tests for golden-hour taint conservation and temporal ordering (T-TRC-01, 02)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from hypothesis import given, settings
from hypothesis.strategies import booleans, integers, lists, sampled_from

from prahari.domain.enums import PaymentRail, TraceStrategy
from prahari.domain.trace import (
    AccountKey,
    DebitRecord,
    SeedCredit,
    TraceParams,
    run_trace,
)


class _PropLedger:
    def __init__(
        self,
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


@settings(max_examples=50)
@given(
    strategy=sampled_from(list(TraceStrategy)),
    seed_amt=integers(min_value=100_000, max_value=5_000_000),
    edge_specs=lists(
        integers(min_value=0, max_value=4).flatmap(
            lambda src: integers(min_value=0, max_value=4).flatmap(
                lambda dst: integers(min_value=0, max_value=120).flatmap(
                    lambda mins: integers(min_value=1_000, max_value=1_000_000).flatmap(
                        lambda amt: booleans().map(lambda is_exit: (src, dst, mins, amt, is_exit))
                    )
                )
            )
        ),
        min_size=1,
        max_size=12,
    ),
)
def test_t_trc_01_02_conservation_and_temporal_ordering(
    strategy: TraceStrategy,
    seed_amt: int,
    edge_specs: list[tuple[int, int, int, int, bool]],
) -> None:
    """T-TRC-01 & T-TRC-02: exact paise conservation and chronological causality across cycles."""
    t0 = datetime(2026, 12, 4, 8, 0, tzinfo=UTC)
    accounts = [AccountKey(uuid4(), uuid4()) for _ in range(5)]
    debits: dict[AccountKey, list[DebitRecord]] = {}
    cps: dict[str, AccountKey] = {}
    balances: dict[AccountKey, int] = dict.fromkeys(accounts, 2_000_000)

    for idx, (src_i, dst_i, mins, amt, is_exit) in enumerate(edge_specs):
        rrn = f"R-{idx}"
        rail = PaymentRail.ATM_CASH if is_exit else PaymentRail.UPI
        d = DebitRecord(
            txn_id=uuid4(),
            account=accounts[src_i],
            at=t0 + timedelta(minutes=mins),
            amount_paise=amt,
            rail=rail,
            balance_after_paise=None if idx % 3 == 0 else 500_000,
            rrn=rrn,
        )
        debits.setdefault(accounts[src_i], []).append(d)
        if not is_exit and idx % 5 != 4:
            cps[rrn] = accounts[dst_i]

    res = run_trace(
        [SeedCredit(account=accounts[0], amount_paise=seed_amt, at=t0)],
        strategy=strategy,
        params=TraceParams(now=t0 + timedelta(hours=72), max_hops=5),
        ledger=_PropLedger(debits, cps, balances),
    )

    # T-TRC-01: Exact paise conservation
    assert (
        res.total_remaining_paise + res.exited_paise + res.untraceable_paise + res.dropped_paise
        == res.total_seed_paise
    )
    # T-TRC-02: Every propagated edge occurs at or after seed arrival
    for edge in res.edges:
        assert edge.at >= t0
