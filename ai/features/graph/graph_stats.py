"""Bounded event-time graph statistics features (no future edges or future observed labels)."""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import datetime
from typing import Any

import pandas as pd


def compute_graph_statistics(
    *,
    txns_df: pd.DataFrame,
    accounts_df: pd.DataFrame,
    rels_df: pd.DataFrame,
    cutoff_ts: datetime,
    max_two_hop_neighbors: int = 200,
    status_accounts_df: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Compute bounded structural graph statistics strictly for edges at or before `cutoff_ts`.

    Rows are produced for ``accounts_df``. Prior suspicious neighbours are looked up in
    ``status_accounts_df`` (default: ``accounts_df``) so that a split's accounts see every
    neighbour whose status was observed before the cutoff, not only neighbours in the same split.
    """
    ts_c = pd.Timestamp(cutoff_ts)
    cutoff = pd.Timestamp(cutoff_ts, tz="UTC") if ts_c.tz is None else ts_c
    eligible_txns = txns_df[txns_df["event_ts"] <= cutoff]
    eligible_rels = rels_df[rels_df["first_seen_ts"] <= cutoff]

    in_deg: dict[str, int] = defaultdict(int)
    out_deg: dict[str, int] = defaultdict(int)
    in_sum: dict[str, int] = defaultdict(int)
    out_sum: dict[str, int] = defaultdict(int)
    in_nbrs: dict[str, set[str]] = defaultdict(set)
    out_nbrs: dict[str, set[str]] = defaultdict(set)
    nbr_insts: dict[str, set[str]] = defaultdict(set)

    for r in eligible_txns.itertuples(index=False):
        p = str(r.payer_account_ref)
        q = str(r.payee_account_ref)
        amt = int(r.amount_paise)
        out_deg[p] += 1
        in_deg[q] += 1
        out_sum[p] += amt
        in_sum[q] += amt
        out_nbrs[p].add(q)
        in_nbrs[q].add(p)
        nbr_insts[p].add(str(r.payee_institution))
        nbr_insts[q].add(str(r.payer_institution))

    dev_to_accts: dict[str, set[str]] = defaultdict(set)
    acct_to_devs: dict[str, set[str]] = defaultdict(set)
    mob_to_accts: dict[str, set[str]] = defaultdict(set)
    acct_to_mobs: dict[str, set[str]] = defaultdict(set)
    for r in eligible_rels.itertuples(index=False):
        if r.rel_type == "USED_DEVICE":
            a, d = str(r.src_id), str(r.dst_id)
            dev_to_accts[d].add(a)
            acct_to_devs[a].add(d)
        elif r.rel_type == "SHARED_MOBILE_IDENTIFIER":
            a, m = str(r.src_id), str(r.dst_id)
            mob_to_accts[m].add(a)
            acct_to_mobs[a].add(m)

    # Prior observed suspicious accounts STRICTLY observed before cutoff_ts (zero label leakage!)
    prior_suspects: set[str] = set()
    status_df = accounts_df if status_accounts_df is None else status_accounts_df
    if "observed_status" in status_df.columns and "observed_at" in status_df.columns:
        mask = (
            status_df["observed_status"].isin(["CONFIRMED_MULE", "SUSPECTED"])
            & status_df["observed_at"].notna()
            & (status_df["observed_at"] <= cutoff)
        )
        prior_suspects = set(status_df.loc[mask, "account_ref"].astype(str))

    rows: list[dict[str, Any]] = []
    for acct_ref in accounts_df["account_ref"].astype(str):
        one_hop = in_nbrs[acct_ref] | out_nbrs[acct_ref]
        two_hop: set[str] = set(one_hop)
        # Sorted: set order of str depends on PYTHONHASHSEED, which made two-hop reach vary per run.
        for nbr in sorted(one_hop)[:50]:
            two_hop.update(in_nbrs[nbr])
            two_hop.update(out_nbrs[nbr])
            if len(two_hop) >= max_two_hop_neighbors:
                break
        two_hop.discard(acct_ref)

        dev_nbrs = {a for d in acct_to_devs[acct_ref] for a in dev_to_accts[d]} - {acct_ref}
        mob_nbrs = {a for m in acct_to_mobs[acct_ref] for a in mob_to_accts[m]} - {acct_ref}

        rows.append(
            {
                "account_ref": acct_ref,
                "graph_in_degree": in_deg[acct_ref],
                "graph_out_degree": out_deg[acct_ref],
                "graph_weighted_in_log": math.log1p(in_sum[acct_ref] / 100.0),
                "graph_weighted_out_log": math.log1p(out_sum[acct_ref] / 100.0),
                "graph_unique_senders": len(in_nbrs[acct_ref]),
                "graph_unique_receivers": len(out_nbrs[acct_ref]),
                "graph_institution_diversity": len(nbr_insts[acct_ref]),
                "graph_shared_device_degree": len(dev_nbrs),
                "graph_shared_mobile_degree": len(mob_nbrs),
                "graph_two_hop_reach": min(len(two_hop), max_two_hop_neighbors),
                "graph_prior_suspicious_neighbors": len(one_hop & prior_suspects),
            }
        )
    return pd.DataFrame(rows)
