"""Clean evaluation truth views separating ground_truth_label from delayed observed_label."""

from __future__ import annotations

from datetime import datetime

import pandas as pd


def extract_evaluation_truth(
    txns_df: pd.DataFrame,
    accounts_df: pd.DataFrame,
    *,
    as_of_ts: datetime | None = None,
) -> dict[str, pd.DataFrame]:
    """Return payer transaction truth and account mule truth frames without feature leakage."""
    payer_truth = pd.DataFrame(
        {
            "txn_id": txns_df["txn_id"],
            "event_ts": txns_df["event_ts"],
            "y_ground_truth": (txns_df["ground_truth_label"] == "APP_SCAM").astype(int),
            "is_hard_negative": txns_df["is_hard_negative"].astype(bool),
            "y_observed": (txns_df["observed_label"] == "REPORTED_FRAUD").astype(int),
            "observed_at": txns_df["observed_at"],
        }
    )
    if as_of_ts is not None:
        ts_val = pd.Timestamp(as_of_ts)
        cutoff = pd.Timestamp(as_of_ts, tz="UTC") if ts_val.tz is None else ts_val
        # Only labels observed at or before as_of_ts are visible in observed-label evaluation!
        visible = payer_truth["observed_at"].notna() & (payer_truth["observed_at"] <= cutoff)
        payer_truth["y_observed_as_of"] = (payer_truth["y_observed"] == 1) & visible
    else:
        payer_truth["y_observed_as_of"] = payer_truth["y_observed"].astype(bool)

    mule_truth = pd.DataFrame(
        {
            "account_ref": accounts_df["account_ref"],
            "y_ground_truth": accounts_df["is_mule_account"].astype(int),
            "is_hard_negative": accounts_df["is_hard_negative"].astype(bool),
            "mule_typology": accounts_df["mule_typology"],
            "y_observed": (accounts_df["observed_status"] == "CONFIRMED_MULE").astype(int),
            "observed_at": accounts_df["observed_at"],
            "first_illicit_credit_ts": accounts_df["first_illicit_credit_ts"],
        }
    )
    return {"payer_truth": payer_truth, "mule_truth": mule_truth}
