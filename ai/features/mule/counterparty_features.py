"""Relationship-level counterparty features strictly bounded by cutoff_ts."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import pandas as pd


def compute_counterparty_relationship_features(
    *,
    account_ref: str,
    rels_df: pd.DataFrame,
    cutoff_ts: datetime,
) -> dict[str, Any]:
    """Compute shared device, shared mobile, and direct relationship counts prior to cutoff_ts."""
    if rels_df.empty:
        return {
            "shared_device_count": 0,
            "shared_mobile_count": 0,
            "account_relationship_count": 0,
        }

    ts_c = pd.Timestamp(cutoff_ts)
    cutoff = pd.Timestamp(cutoff_ts, tz="UTC") if ts_c.tz is None else ts_c
    eligible = rels_df[rels_df["first_seen_ts"] <= cutoff]

    my_devs = set(
        eligible[(eligible["src_id"] == account_ref) & (eligible["rel_type"] == "USED_DEVICE")][
            "dst_id"
        ].astype(str)
    )
    co_dev_accts = set(
        eligible[(eligible["rel_type"] == "USED_DEVICE") & (eligible["dst_id"].astype(str).isin(my_devs))][
            "src_id"
        ].astype(str)
    ) - {account_ref}

    my_mobs = set(
        eligible[(eligible["src_id"] == account_ref) & (eligible["rel_type"] == "SHARED_MOBILE_IDENTIFIER")][
            "dst_id"
        ].astype(str)
    )
    co_mob_accts = set(
        eligible[
            (eligible["rel_type"] == "SHARED_MOBILE_IDENTIFIER")
            & (eligible["dst_id"].astype(str).isin(my_mobs))
        ]["src_id"].astype(str)
    ) - {account_ref}

    direct_rels = eligible[
        ((eligible["src_id"] == account_ref) | (eligible["dst_id"] == account_ref))
        & (eligible["rel_type"] == "RELATED_TO_ACCOUNT")
    ]
    return {
        "shared_device_count": len(co_dev_accts),
        "shared_mobile_count": len(co_mob_accts),
        "account_relationship_count": len(direct_rels),
    }
