"""Point-in-time payer transaction features (IST-aware, shared offline & online)."""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any

from prahari.core.timeutil import IST


def compute_transaction_features(
    *,
    amount_paise: int,
    event_ts: datetime,
    prev_txn_ts: datetime | None,
) -> dict[str, Any]:
    """Compute point-in-time transaction attributes without future information."""
    ist_dt = event_ts.astimezone(IST)
    hour_ist = int(ist_dt.hour)
    time_since_prev = (
        float((event_ts - prev_txn_ts).total_seconds())
        if prev_txn_ts is not None and prev_txn_ts < event_ts
        else None
    )
    return {
        "amount_paise": int(amount_paise),
        "log1p_amount_inr": math.log1p(max(amount_paise, 0) / 100.0),
        "hour_ist": hour_ist,
        "is_night_ist": hour_ist >= 23 or hour_ist < 5,
        "is_weekend_ist": ist_dt.weekday() >= 5,
        "time_since_prev_txn_seconds": time_since_prev,
    }
