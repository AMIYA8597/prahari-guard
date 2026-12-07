"""Edge tensor construction with temporal cutoff enforcement and duplicate deduplication."""

from __future__ import annotations

import math
from datetime import datetime

import pandas as pd
import torch


def build_hetero_edges(
    *,
    txns_df: pd.DataFrame,
    accounts_df: pd.DataFrame,
    rels_df: pd.DataFrame,
    node_maps: dict[str, dict[str, int]],
    cutoff_ts: datetime,
) -> tuple[
    dict[tuple[str, str, str], torch.Tensor],
    dict[tuple[str, str, str], torch.Tensor],
    datetime | None,
]:
    """Build edge_index and edge_attr tensors for all heterogeneous edge types <= cutoff_ts."""
    ts_c = pd.Timestamp(cutoff_ts)
    cutoff = pd.Timestamp(cutoff_ts, tz="UTC") if ts_c.tz is None else ts_c

    eligible_txns = txns_df[txns_df["event_ts"] <= cutoff].sort_values(
        ["event_ts", "txn_id"], kind="mergesort"
    )
    eligible_rels = rels_df[rels_df["first_seen_ts"] <= cutoff]

    acct_map = node_maps["ACCOUNT"]
    dev_map = node_maps["DEVICE"]
    mob_map = node_maps["MOBILE_IDENTIFIER"]
    inst_map = node_maps["INSTITUTION"]

    max_edge_ts: datetime | None = None
    if not eligible_txns.empty:
        max_edge_ts = eligible_txns["event_ts"].max().to_pydatetime()

    # 1. (ACCOUNT, TRANSFERRED_TO, ACCOUNT) & reverse (ACCOUNT, RECEIVED_FROM, ACCOUNT)
    # Deduplicate / aggregate parallel edges or retain up to latest edge with aggregate features
    edge_pairs: dict[tuple[int, int], tuple[float, int, float, float]] = {}
    last_ts_by_pair: dict[tuple[int, int], float] = {}
    for row in eligible_txns.itertuples(index=False):
        src_ref = str(row.payer_account_ref)
        dst_ref = str(row.payee_account_ref)
        if src_ref not in acct_map or dst_ref not in acct_map:
            continue
        u = acct_map[src_ref]
        v = acct_map[dst_ref]
        ts_sec = float(pd.Timestamp(row.event_ts).timestamp())
        prev_sec = last_ts_by_pair.get((u, v), ts_sec)
        dt_sec = max(0.0, ts_sec - prev_sec)
        last_ts_by_pair[(u, v)] = ts_sec
        cross_inst = 1.0 if str(row.payer_institution) != str(row.payee_institution) else 0.0
        amt_inr = float(int(row.amount_paise)) / 100.0
        prev_amt, prev_cnt, _, _ = edge_pairs.get((u, v), (0.0, 0, cross_inst, dt_sec))
        edge_pairs[(u, v)] = (prev_amt + amt_inr, prev_cnt + 1, cross_inst, math.log1p(dt_sec))

    if edge_pairs:
        src_idx = [u for u, _ in edge_pairs]
        dst_idx = [v for _, v in edge_pairs]
        attrs = [
            [math.log1p(tot_amt), float(cnt), cross_inst, dt_log]
            for (tot_amt, cnt, cross_inst, dt_log) in edge_pairs.values()
        ]
        t_edge_index = torch.tensor([src_idx, dst_idx], dtype=torch.long)
        t_edge_attr = torch.tensor(attrs, dtype=torch.float32)
        rev_edge_index = torch.tensor([dst_idx, src_idx], dtype=torch.long)
        rev_edge_attr = t_edge_attr.clone()
    else:
        t_edge_index = torch.empty((2, 0), dtype=torch.long)
        t_edge_attr = torch.empty((0, 4), dtype=torch.float32)
        rev_edge_index = torch.empty((2, 0), dtype=torch.long)
        rev_edge_attr = torch.empty((0, 4), dtype=torch.float32)

    edge_indices: dict[tuple[str, str, str], torch.Tensor] = {
        ("ACCOUNT", "TRANSFERRED_TO", "ACCOUNT"): t_edge_index,
        ("ACCOUNT", "RECEIVED_FROM", "ACCOUNT"): rev_edge_index,
    }
    edge_attrs: dict[tuple[str, str, str], torch.Tensor] = {
        ("ACCOUNT", "TRANSFERRED_TO", "ACCOUNT"): t_edge_attr,
        ("ACCOUNT", "RECEIVED_FROM", "ACCOUNT"): rev_edge_attr,
    }

    # 2. USED_DEVICE / SHARED_MOBILE_IDENTIFIER / RELATED_TO_ACCOUNT
    dev_pairs: set[tuple[int, int]] = set()
    mob_pairs: set[tuple[int, int]] = set()
    rel_acct_pairs: set[tuple[int, int]] = set()

    for r in eligible_rels.itertuples(index=False):
        s, d, rt = str(r.src_id), str(r.dst_id), str(r.rel_type)
        if rt == "USED_DEVICE" and s in acct_map and d in dev_map:
            dev_pairs.add((acct_map[s], dev_map[d]))
        elif rt == "SHARED_MOBILE_IDENTIFIER" and s in acct_map and d in mob_map:
            mob_pairs.add((acct_map[s], mob_map[d]))
        elif rt == "RELATED_TO_ACCOUNT" and s in acct_map and d in acct_map:
            rel_acct_pairs.add((acct_map[s], acct_map[d]))
            rel_acct_pairs.add((acct_map[d], acct_map[s]))

    def _pair_tensors(pairs: set[tuple[int, int]]) -> tuple[torch.Tensor, torch.Tensor]:
        if not pairs:
            return torch.empty((2, 0), dtype=torch.long), torch.empty((2, 0), dtype=torch.long)
        ordered = sorted(pairs)
        s_list = [p[0] for p in ordered]
        d_list = [p[1] for p in ordered]
        return (
            torch.tensor([s_list, d_list], dtype=torch.long),
            torch.tensor([d_list, s_list], dtype=torch.long),
        )

    du, dv = _pair_tensors(dev_pairs)
    edge_indices[("ACCOUNT", "USED_DEVICE", "DEVICE")] = du
    edge_indices[("DEVICE", "USED_BY_ACCOUNT", "ACCOUNT")] = dv

    mu, mv = _pair_tensors(mob_pairs)
    edge_indices[("ACCOUNT", "SHARED_MOBILE_IDENTIFIER", "MOBILE_IDENTIFIER")] = mu
    edge_indices[("MOBILE_IDENTIFIER", "MOBILE_OF_ACCOUNT", "ACCOUNT")] = mv

    # 3. BELONGS_TO_INSTITUTION
    inst_pairs: set[tuple[int, int]] = set()
    for arow in accounts_df.itertuples(index=False):
        ar = str(arow.account_ref)
        ir = str(arow.institution)
        if ar in acct_map and ir in inst_map:
            inst_pairs.add((acct_map[ar], inst_map[ir]))
    iu, iv = _pair_tensors(inst_pairs)
    edge_indices[("ACCOUNT", "BELONGS_TO_INSTITUTION", "INSTITUTION")] = iu
    edge_indices[("INSTITUTION", "HAS_ACCOUNT", "ACCOUNT")] = iv

    # 4. RELATED_TO_ACCOUNT
    ru, _ = _pair_tensors(rel_acct_pairs)
    edge_indices[("ACCOUNT", "RELATED_TO_ACCOUNT", "ACCOUNT")] = ru

    return edge_indices, edge_attrs, max_edge_ts
