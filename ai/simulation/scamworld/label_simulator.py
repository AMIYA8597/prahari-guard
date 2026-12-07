"""Delayed and incomplete label simulator separating ground truth from observed labels."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import numpy as np
import pandas as pd


def simulate_delayed_observed_labels(
    rng: np.random.Generator,
    txns_df: pd.DataFrame,
    accounts_df: pd.DataFrame,
    *,
    app_report_rate: float = 0.68,
    mule_confirm_rate: float = 0.58,
    hard_neg_false_alert_rate: float = 0.12,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Attach delayed & incomplete observed_label / observed_at without mutating ground truth."""
    txns = txns_df.copy()
    accts = accounts_df.copy()

    obs_labels: list[str] = []
    inv_statuses: list[str] = []
    obs_timestamps: list[Any] = []

    for row in txns.itertuples(index=False):
        gt = str(row.ground_truth_label)
        ev_ts = row.event_ts
        if gt == "APP_SCAM":
            if rng.random() < app_report_rate:
                delay_h = float(rng.uniform(2.0, 96.0))
                obs_labels.append("REPORTED_FRAUD")
                inv_statuses.append("INVESTIGATED_CONFIRMED")
                obs_timestamps.append(ev_ts + timedelta(hours=delay_h))
            else:
                obs_labels.append("UNREPORTED")
                inv_statuses.append("UNKNOWN")
                obs_timestamps.append(pd.NaT)
        elif gt == "MULE_TRANSFER":
            if rng.random() < mule_confirm_rate:
                delay_h = float(rng.uniform(12.0, 144.0))
                obs_labels.append("CONFIRMED_MULE")
                inv_statuses.append("INVESTIGATED_CONFIRMED")
                obs_timestamps.append(ev_ts + timedelta(hours=delay_h))
            else:
                obs_label = "SUSPECTED" if rng.random() < 0.30 else "UNREPORTED"
                obs_labels.append(obs_label)
                inv_statuses.append("IN_REVIEW" if obs_label == "SUSPECTED" else "UNKNOWN")
                obs_timestamps.append(ev_ts + timedelta(hours=24.0) if obs_label == "SUSPECTED" else pd.NaT)
        elif gt == "HARD_NEGATIVE":
            if rng.random() < hard_neg_false_alert_rate:
                obs_labels.append("CLEARED_GENUINE")
                inv_statuses.append("CLOSED_FALSE_POSITIVE")
                obs_timestamps.append(ev_ts + timedelta(hours=float(rng.uniform(4.0, 48.0))))
            else:
                obs_labels.append("UNREPORTED")
                inv_statuses.append("NONE")
                obs_timestamps.append(pd.NaT)
        else:
            obs_labels.append("UNREPORTED")
            inv_statuses.append("NONE")
            obs_timestamps.append(pd.NaT)

    txns["observed_label"] = obs_labels
    txns["investigation_status"] = inv_statuses
    txns["observed_at"] = pd.to_datetime(obs_timestamps, utc=True)

    # Account-level delayed observed status
    acct_obs: list[str] = []
    acct_obs_at: list[Any] = []
    acct_first_illicit: list[Any] = []

    mule_in = (
        txns[txns["ground_truth_label"].isin(["APP_SCAM", "MULE_TRANSFER"])]
        .groupby("payee_account_ref")["event_ts"]
        .min()
        .to_dict()
    )
    for arow in accts.itertuples(index=False):
        first_ts = mule_in.get(arow.account_ref, pd.NaT)
        acct_first_illicit.append(first_ts)
        if bool(arow.is_mule_account):
            if rng.random() < mule_confirm_rate:
                acct_obs.append("CONFIRMED_MULE")
                anchor = first_ts if pd.notna(first_ts) else arow.opened_at + timedelta(days=5)
                acct_obs_at.append(anchor + timedelta(hours=float(rng.uniform(18.0, 120.0))))
            elif rng.random() < 0.35:
                acct_obs.append("SUSPECTED")
                anchor = first_ts if pd.notna(first_ts) else arow.opened_at + timedelta(days=5)
                acct_obs_at.append(anchor + timedelta(hours=24.0))
            else:
                acct_obs.append("UNREPORTED")
                acct_obs_at.append(pd.NaT)
        elif bool(arow.is_hard_negative):
            if rng.random() < hard_neg_false_alert_rate:
                acct_obs.append("CLEARED_GENUINE")
                acct_obs_at.append(pd.NaT)
            else:
                acct_obs.append("UNREPORTED")
                acct_obs_at.append(pd.NaT)
        else:
            acct_obs.append("UNREPORTED")
            acct_obs_at.append(pd.NaT)

    accts["observed_status"] = acct_obs
    accts["observed_at"] = pd.to_datetime(acct_obs_at, utc=True)
    accts["first_illicit_credit_ts"] = pd.to_datetime(acct_first_illicit, utc=True)
    return txns, accts
