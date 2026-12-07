"""Account-level mule feature calculations strictly bounded by cutoff_ts."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pandas as pd


def compute_account_level_features(
    *,
    opened_at: datetime,
    declared_monthly_credit_paise: int,
    acct_txns: pd.DataFrame,
    cutoff_ts: datetime,
) -> dict[str, Any]:
    """Compute account age, activity age, dormancy gap, and 30d volumes up to cutoff_ts."""
    age_days = max(0, (cutoff_ts - opened_at).days)
    if acct_txns.empty:
        return {
            "account_age_days": age_days,
            "account_activity_age_days": 0.0,
            "dormancy_period_days": 0.0,
            "declared_monthly_credit_paise": int(declared_monthly_credit_paise),
            "declared_ratio_30d": 0.0 if declared_monthly_credit_paise > 0 else None,
            "txn_count_30d": 0,
            "incoming_amount_30d_paise": 0,
            "outgoing_amount_30d_paise": 0,
            "unique_senders_30d": 0,
            "unique_receivers_30d": 0,
        }

    times = acct_txns["event_ts"].sort_values()
    activity_age = max(0.0, (cutoff_ts - times.iloc[0].to_pydatetime()).total_seconds() / 86400.0)
    if len(times) >= 2:
        gaps_days = times.diff().dropna().dt.total_seconds() / 86400.0
        dormancy_days = float(gaps_days.max())
    else:
        dormancy_days = 0.0

    c30 = cutoff_ts - timedelta(days=30)
    recent = acct_txns[acct_txns["event_ts"] >= c30]
    credit_rows = recent[recent["direction"] == "CREDIT"]
    debit_rows = recent[recent["direction"] == "DEBIT"]
    in_30d = int(credit_rows["amount_paise"].sum())
    out_30d = int(debit_rows["amount_paise"].sum())
    declared_ratio = (
        float(in_30d) / float(declared_monthly_credit_paise) if declared_monthly_credit_paise > 0 else None
    )
    return {
        "account_age_days": age_days,
        "account_activity_age_days": activity_age,
        "dormancy_period_days": dormancy_days,
        "declared_monthly_credit_paise": int(declared_monthly_credit_paise),
        "declared_ratio_30d": declared_ratio,
        "txn_count_30d": len(recent),
        "incoming_amount_30d_paise": in_30d,
        "outgoing_amount_30d_paise": out_30d,
        "unique_senders_30d": int(credit_rows["counterparty_ref"].nunique()),
        "unique_receivers_30d": int(debit_rows["counterparty_ref"].nunique()),
    }
