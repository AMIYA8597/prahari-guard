"""Pass-through & FIFO dwell features reusing Part 1 InflowQueue & weighted_median."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd

from prahari.domain.features.streaming import DwellTxn, InflowQueue, update_dwell, weighted_median


def compute_pass_through_features(
    *,
    acct_txns: pd.DataFrame,
    cutoff_ts: datetime,
) -> dict[str, Any]:
    """Compute FIFO dwell holding times, 1h/24h pass-through, and amount fragmentation."""
    c30 = cutoff_ts - timedelta(days=30)
    tx30 = acct_txns[acct_txns["event_ts"] >= c30].sort_values("event_ts")
    in_30d = int(tx30[tx30["direction"] == "CREDIT"]["amount_paise"].sum())
    out_30d = int(tx30[tx30["direction"] == "DEBIT"]["amount_paise"].sum())

    in_to_out = float(out_30d) / float(max(in_30d, 1)) if in_30d > 0 else 0.0
    retained = (
        float(np.clip(float(in_30d - out_30d) / float(max(in_30d, 1)), -1.0, 1.0)) if in_30d > 0 else 0.0
    )

    # Run Part 1 exact FIFO dwell over last 72h window
    c72 = cutoff_ts - timedelta(hours=72)
    tx72 = acct_txns[acct_txns["event_ts"] >= c72].sort_values("event_ts")
    queue = InflowQueue()
    fast_1h = 0
    fast_24h = 0
    matched = 0
    for row in tx72.itertuples(index=False):
        ev_ts = row.event_ts.to_pydatetime() if hasattr(row.event_ts, "to_pydatetime") else row.event_ts
        direction = "CREDIT" if row.direction == "CREDIT" else "DEBIT"
        upd = update_dwell(
            queue,
            DwellTxn(direction=direction, at=ev_ts, amount_paise=int(row.amount_paise)),
            window=timedelta(hours=1),
        )
        fast_1h += upd.fast_out_paise
        matched += upd.matched_paise
        for dwell_td, paise in upd.samples:
            if dwell_td <= timedelta(hours=24):
                fast_24h += paise

    pt_1h = float(fast_1h) / float(matched) if matched > 0 else None
    same_day_frac = float(fast_24h) / float(matched) if matched > 0 else 0.0
    med_dwell = weighted_median(list(queue.samples))

    debits = tx30[tx30["direction"] == "DEBIT"]["amount_paise"].to_numpy(dtype=np.float64)
    frag = float(np.std(debits) / np.mean(debits)) if len(debits) >= 2 and float(np.mean(debits)) > 0 else 0.0

    return {
        "incoming_to_outgoing_ratio_30d": in_to_out,
        "pass_through_ratio_1h": pt_1h,
        "median_dwell_minutes": med_dwell,
        "estimated_retained_fraction": retained,
        "same_day_outgoing_fraction": same_day_frac,
        "amount_fragmentation_ratio": frag,
    }
