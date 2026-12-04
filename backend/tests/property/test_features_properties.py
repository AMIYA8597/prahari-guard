"""Property-based tests for Phase B5 streaming algorithms (T-FEAT-02, T-FEAT-04)."""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta

from hypothesis import given
from hypothesis import strategies as st

from prahari.domain.features import (
    DwellTxn,
    InflowQueue,
    Welford,
    update_dwell,
    weighted_median,
)

_BASE_TS = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)


@given(
    samples=st.lists(
        st.floats(min_value=-1e6, max_value=1e6, allow_nan=False, allow_infinity=False),
        min_size=2,
        max_size=200,
    )
)
def test_t_feat_02_welford_matches_two_pass_variance(samples: list[float]) -> None:
    """T-FEAT-02: Welford running std matches exact two-pass variance within tight floating tolerance."""
    w = Welford()
    for x in samples:
        w = w.push(x)

    mean_exact = sum(samples) / len(samples)
    var_exact = sum((x - mean_exact) ** 2 for x in samples) / (len(samples) - 1)
    std_exact = math.sqrt(var_exact)

    assert w.n == len(samples)
    assert math.isclose(w.mean, mean_exact, rel_tol=1e-9, abs_tol=1e-9)
    std_w = w.std()
    assert std_w is not None
    assert math.isclose(std_w, std_exact, rel_tol=1e-7, abs_tol=1e-7)


@given(
    events=st.lists(
        st.tuples(
            st.sampled_from(["CREDIT", "DEBIT"]),
            st.integers(min_value=1, max_value=10_000_000),
            st.integers(min_value=0, max_value=180),
        ),
        min_size=1,
        max_size=100,
    )
)
def test_t_feat_04_fifo_dwell_conserves_paise(
    events: list[tuple[str, int, int]],
) -> None:
    """T-FEAT-04: FIFO lot matching conserves every paisa across arbitrary credit/debit streams."""
    queue = InflowQueue()
    t = _BASE_TS
    total_credits = 0
    total_matched = 0
    total_unmatched = 0

    for direction, amt, delta_minutes in events:
        t = t + timedelta(minutes=delta_minutes)
        kind = "CREDIT" if direction == "CREDIT" else "DEBIT"
        if kind == "CREDIT":
            total_credits += amt
        upd = update_dwell(queue, DwellTxn(direction=kind, at=t, amount_paise=amt))
        assert upd.fast_out_paise <= upd.matched_paise
        if kind == "DEBIT":
            assert upd.matched_paise + upd.unmatched_paise == amt
            assert sum(take for _, take in upd.samples) == upd.matched_paise
            total_matched += upd.matched_paise
            total_unmatched += upd.unmatched_paise
        else:
            # Credit may age out lots older than 72h, only verify non-negative invariants
            assert upd.matched_paise == 0

    # If no lot aged out > 72h (100 * 180 min <= 18_000 min; check when span <= 72h):
    if (t - _BASE_TS) <= timedelta(hours=72):
        remaining_in_lots = sum(lot.remaining_paise for lot in queue.lots)
        # Note: bounded deque maxlen=200 never drops for max_size=100
        assert total_credits == total_matched + remaining_in_lots


@given(
    pairs=st.lists(
        st.tuples(
            st.floats(min_value=0.0, max_value=10000.0, allow_nan=False, allow_infinity=False),
            st.integers(min_value=1, max_value=1_000_000),
        ),
        min_size=1,
        max_size=50,
    )
)
def test_weighted_median_bounded_by_min_max(pairs: list[tuple[float, int]]) -> None:
    """Weighted median always falls within [min(values), max(values)]."""
    med = weighted_median(pairs)
    assert med is not None
    vals = [v for v, _ in pairs]
    assert min(vals) <= med <= max(vals)
