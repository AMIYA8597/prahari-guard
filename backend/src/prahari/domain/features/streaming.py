"""Pure streaming feature algorithms: sliding windows, Welford stats, FIFO dwell matching."""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

MS_PER_SECOND = 1_000
MS_PER_HOUR = 3_600_000
MS_PER_DAY = 86_400_000
HOURS_IN_7D = 168
MIN_WELFORD_STD = 1e-6
MIN_WELFORD_COUNT = 5
MAX_INFLOW_LOTS = 200
MAX_LOT_AGE = timedelta(hours=72)
MAX_DWELL_SAMPLES = 50


def hour_bucket_utc(epoch_ms: int) -> int:
    """Return integer UTC hour index (`epoch_ms // 3_600_000`) for 7-day rollups."""
    return epoch_ms // MS_PER_HOUR


@dataclass(frozen=True, slots=True)
class Welford:
    """Numerically stable running mean and variance accumulator (Knuth/Welford)."""

    n: int = 0
    mean: float = 0.0
    m2: float = 0.0

    def push(self, x: float) -> Welford:
        """Return a new Welford state with observation `x` folded in."""
        n = self.n + 1
        delta = x - self.mean
        mean = self.mean + delta / n
        m2 = self.m2 + delta * (x - mean)
        return Welford(n=n, mean=mean, m2=m2)

    def std(self) -> float | None:
        """Return sample standard deviation, or None if fewer than 2 samples."""
        if self.n < 2:  # noqa: PLR2004
            return None
        return math.sqrt(max(self.m2, 0.0) / (self.n - 1))


def amount_z(stats: Welford, amount_paise: int) -> float | None:
    """Compute z-score of `log1p(amount_paise / 100)` per S9.3."""
    if stats.n < MIN_WELFORD_COUNT:
        return None
    std = stats.std()
    if std is None or std < MIN_WELFORD_STD:
        return None
    x = math.log1p(max(amount_paise, 0) / 100.0)
    return (x - stats.mean) / std


@dataclass(frozen=True, slots=True)
class VelocityAttempt:
    """A single outgoing attempt stored for velocity window evaluation."""

    at_ms: int
    decision_id: str
    amount_paise: int
    payee_bidx_hex: str


@dataclass(frozen=True, slots=True)
class VelocitySummary:
    """Exact sliding-window velocity aggregates over 1h, 24h, and 7d."""

    out_count_1h: int
    out_sum_1h_paise: int
    out_count_24h: int
    out_sum_24h_paise: int
    out_count_7d: int
    out_sum_7d_paise: int
    new_payees_7d: int


def compute_velocity_window(
    attempts: Sequence[VelocityAttempt],
    *,
    now_ms: int,
) -> VelocitySummary:
    """Evaluate exact 1h, 24h millisecond windows and 168-hour bucket rollup for 7d.

    Window boundaries are closed on both ends:
    - 1h:  `now_ms - 3_600_000 <= at_ms <= now_ms`
    - 24h: `now_ms - 86_400_000 <= at_ms <= now_ms`
    - 7d:  `hour_bucket_utc(now_ms) - 167 <= hour_bucket_utc(at_ms) and at_ms <= now_ms`
    """
    cutoff_1h = now_ms - MS_PER_HOUR
    cutoff_24h = now_ms - MS_PER_DAY
    min_hour_7d = hour_bucket_utc(now_ms) - (HOURS_IN_7D - 1)

    c1 = 0
    s1 = 0
    c24 = 0
    s24 = 0
    c7 = 0
    s7 = 0
    payees_7d: set[str] = set()

    for item in attempts:
        if item.at_ms > now_ms:
            continue
        item_hour = hour_bucket_utc(item.at_ms)
        if item_hour >= min_hour_7d:
            c7 += 1
            s7 += item.amount_paise
            payees_7d.add(item.payee_bidx_hex)
        if item.at_ms >= cutoff_24h:
            c24 += 1
            s24 += item.amount_paise
        if item.at_ms >= cutoff_1h:
            c1 += 1
            s1 += item.amount_paise

    return VelocitySummary(
        out_count_1h=c1,
        out_sum_1h_paise=s1,
        out_count_24h=c24,
        out_sum_24h_paise=s24,
        out_count_7d=c7,
        out_sum_7d_paise=s7,
        new_payees_7d=len(payees_7d),
    )


TxnDirectionKind = Literal["CREDIT", "DEBIT"]


@dataclass(slots=True)
class InflowLot:
    """Mutable remaining credit lot tracked for FIFO dwell matching."""

    arrived_at: datetime
    remaining_paise: int


@dataclass(frozen=True, slots=True)
class DwellTxn:
    """Normalized credit or debit transaction for FIFO dwell updates."""

    direction: TxnDirectionKind
    at: datetime
    amount_paise: int


@dataclass(frozen=True, slots=True)
class DwellUpdate:
    """Result of matching a single transaction against open inflow lots."""

    samples: tuple[tuple[timedelta, int], ...]
    fast_out_paise: int
    matched_paise: int
    unmatched_paise: int

    @classmethod
    def empty(cls) -> DwellUpdate:
        """Return zero-impact update for credit events."""
        return cls(samples=(), fast_out_paise=0, matched_paise=0, unmatched_paise=0)


class InflowQueue:
    """Bounded FIFO credit lot queue (`<= 200` lots, `<= 72h` horizon)."""

    __slots__ = ("lots", "samples")

    def __init__(
        self,
        lots: Sequence[InflowLot] = (),
        samples: Sequence[tuple[float, int]] = (),
    ) -> None:
        self.lots: deque[InflowLot] = deque(lots, maxlen=MAX_INFLOW_LOTS)
        self.samples: deque[tuple[float, int]] = deque(samples, maxlen=MAX_DWELL_SAMPLES)


def _prune_old_lots(state: InflowQueue, now: datetime) -> None:
    cutoff = now - MAX_LOT_AGE
    while state.lots and state.lots[0].arrived_at < cutoff:
        state.lots.popleft()


def update_dwell(
    state: InflowQueue,
    event: DwellTxn,
    *,
    window: timedelta = timedelta(hours=1),
) -> DwellUpdate:
    """Match a debit against FIFO credit lots or enqueue a credit lot (S9.5)."""
    _prune_old_lots(state, event.at)

    if event.direction == "CREDIT":
        if event.amount_paise > 0:
            state.lots.append(InflowLot(arrived_at=event.at, remaining_paise=event.amount_paise))
        return DwellUpdate.empty()

    remaining = max(event.amount_paise, 0)
    matched: list[tuple[timedelta, int]] = []
    fast_out = 0
    matched_total = 0

    while remaining > 0 and state.lots:
        lot = state.lots[0]
        if lot.arrived_at > event.at:
            break
        take = min(remaining, lot.remaining_paise)
        dwell = event.at - lot.arrived_at
        matched.append((dwell, take))
        state.samples.append((dwell.total_seconds() / 60.0, take))
        matched_total += take
        if dwell <= window:
            fast_out += take
        lot.remaining_paise -= take
        remaining -= take
        if lot.remaining_paise == 0:
            state.lots.popleft()

    return DwellUpdate(
        samples=tuple(matched),
        fast_out_paise=fast_out,
        matched_paise=matched_total,
        unmatched_paise=remaining,
    )


def weighted_median(samples: Sequence[tuple[float, int]]) -> float | None:
    """Compute weighted median over `(value, weight_paise)` samples (S9.5)."""
    positive = [(float(val), int(w)) for val, w in samples if w > 0]
    if not positive:
        return None
    positive.sort(key=lambda pair: pair[0])
    total_weight = sum(w for _, w in positive)
    half = total_weight / 2.0
    cumulative = 0
    for val, weight in positive:
        cumulative += weight
        if cumulative >= half:
            return val
    return positive[-1][0]
