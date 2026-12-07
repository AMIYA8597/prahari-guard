"""Temporal burstiness and dormancy reactivation mule features."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd


def compute_temporal_mule_features(
    *,
    acct_txns: pd.DataFrame,
    cutoff_ts: datetime,
) -> dict[str, Any]:
    """Compute inter-arrival CV, burstiness index, dormancy reactivation, and new-device burst."""
    if acct_txns.empty or len(acct_txns) < 2:
        return {
            "inter_arrival_cv": 0.0,
            "burstiness_index": 0.0,
            "dormant_reactivated": False,
            "new_device_before_burst": False,
        }

    ordered = acct_txns.sort_values("event_ts")
    dts = ordered["event_ts"].diff().dropna().dt.total_seconds().to_numpy(dtype=np.float64)
    mean_dt = float(np.mean(dts))
    std_dt = float(np.std(dts))
    cv = std_dt / max(mean_dt, 1.0)
    burstiness = (std_dt - mean_dt) / max(std_dt + mean_dt, 1.0)

    c24 = cutoff_ts - timedelta(hours=24)
    recent_24h = ordered[ordered["event_ts"] >= c24]
    prior = ordered[ordered["event_ts"] < c24]
    if len(recent_24h) >= 3 and not prior.empty:
        gap_days = (recent_24h["event_ts"].iloc[0] - prior["event_ts"].iloc[-1]).total_seconds() / 86400.0
        dormant_reactivated = gap_days >= 10.0
    else:
        dormant_reactivated = False

    c7 = cutoff_ts - timedelta(days=7)
    recent_7d = ordered[ordered["event_ts"] >= c7]
    new_dev = (
        bool(recent_7d["session_new_device"].any()) if "session_new_device" in recent_7d.columns else False
    )

    return {
        "inter_arrival_cv": float(cv),
        "burstiness_index": float(burstiness),
        "dormant_reactivated": bool(dormant_reactivated),
        "new_device_before_burst": new_dev,
    }
