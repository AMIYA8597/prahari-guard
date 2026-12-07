"""Node feature extraction for heterogeneous transaction graphs (ACCOUNT, DEVICE, MOBILE, INSTITUTION)."""

from __future__ import annotations

from datetime import datetime

import numpy as np
import pandas as pd
import torch

from ai.features.graph.graph_stats import compute_graph_statistics
from ai.features.mule.builder import build_mule_feature_dataset
from ai.features.versioning import MULE_GRAPH_STAT_FEATURES, MULE_MODEL_TABULAR_FEATURES


def build_hetero_node_features(
    *,
    txns_df: pd.DataFrame,
    accounts_df: pd.DataFrame,
    rels_df: pd.DataFrame,
    cutoff_ts: datetime,
) -> tuple[dict[str, torch.Tensor], dict[str, dict[str, int]]]:
    """Construct pseudonymous node feature tensors and ID->index maps strictly at or before cutoff_ts."""
    ts_c = pd.Timestamp(cutoff_ts)
    cutoff = pd.Timestamp(cutoff_ts, tz="UTC") if ts_c.tz is None else ts_c
    eligible_rels = rels_df[rels_df["first_seen_ts"] <= cutoff]

    acct_ids = sorted(accounts_df["account_ref"].astype(str).unique().tolist())
    dev_ids = sorted(
        set(eligible_rels[eligible_rels["dst_type"] == "DEVICE"]["dst_id"].astype(str))
        | set(accounts_df["primary_device_id"].astype(str))
    )
    mob_ids = sorted(
        set(eligible_rels[eligible_rels["dst_type"] == "MOBILE_IDENTIFIER"]["dst_id"].astype(str))
        | set(accounts_df["primary_mobile_id"].astype(str))
    )
    inst_ids = sorted(accounts_df["institution"].astype(str).unique().tolist())

    node_maps: dict[str, dict[str, int]] = {
        "ACCOUNT": {k: i for i, k in enumerate(acct_ids)},
        "DEVICE": {k: i for i, k in enumerate(dev_ids)},
        "MOBILE_IDENTIFIER": {k: i for i, k in enumerate(mob_ids)},
        "INSTITUTION": {k: i for i, k in enumerate(inst_ids)},
    }

    # ACCOUNT features: tabular mule + graph stats (z-normalized for stable GNN training)
    mule_df = build_mule_feature_dataset(
        txns_df=txns_df,
        accounts_df=accounts_df,
        rels_df=rels_df,
        cutoff_ts=cutoff_ts,
    )
    gstat_df = compute_graph_statistics(
        txns_df=txns_df,
        accounts_df=accounts_df,
        rels_df=rels_df,
        cutoff_ts=cutoff_ts,
    )
    merged = (
        mule_df.merge(gstat_df, on="account_ref", how="left")
        .set_index("account_ref")
        .loc[acct_ids]
        .reset_index()
    )

    feat_cols = list(MULE_MODEL_TABULAR_FEATURES) + list(MULE_GRAPH_STAT_FEATURES)
    mat_cols = [
        pd.to_numeric(merged[c], errors="coerce").fillna(0.0).to_numpy(dtype=np.float32) for c in feat_cols
    ]
    raw_acct_x = np.column_stack(mat_cols)
    # Log-compress large monetary columns before standardizing
    acct_x = np.sign(raw_acct_x) * np.log1p(np.abs(raw_acct_x))
    mean = np.mean(acct_x, axis=0, keepdims=True)
    std = np.where(np.std(acct_x, axis=0, keepdims=True) > 1e-6, np.std(acct_x, axis=0, keepdims=True), 1.0)
    acct_x = (acct_x - mean) / std

    # DEVICE features: [linked_account_count, is_shared_device]
    dev_deg = (
        eligible_rels[eligible_rels["rel_type"] == "USED_DEVICE"]
        .groupby("dst_id")["src_id"]
        .nunique()
        .to_dict()
    )
    dev_x = np.asarray(
        [[float(dev_deg.get(d, 0)), float(dev_deg.get(d, 0) > 1)] for d in dev_ids],
        dtype=np.float32,
    )

    # MOBILE_IDENTIFIER features: [linked_account_count, is_shared_mobile]
    mob_deg = (
        eligible_rels[eligible_rels["rel_type"] == "SHARED_MOBILE_IDENTIFIER"]
        .groupby("dst_id")["src_id"]
        .nunique()
        .to_dict()
    )
    mob_x = np.asarray(
        [[float(mob_deg.get(m, 0)), float(mob_deg.get(m, 0) > 1)] for m in mob_ids],
        dtype=np.float32,
    )

    # INSTITUTION features: [account_count_log, one_hot_idx_scaled]
    inst_counts = accounts_df["institution"].astype(str).value_counts().to_dict()
    inst_x = np.asarray(
        [
            [float(np.log1p(inst_counts.get(ins, 0))), float(idx) / max(1.0, float(len(inst_ids)))]
            for idx, ins in enumerate(inst_ids)
        ],
        dtype=np.float32,
    )

    node_x = {
        "ACCOUNT": torch.tensor(acct_x, dtype=torch.float32),
        "DEVICE": torch.tensor(dev_x, dtype=torch.float32),
        "MOBILE_IDENTIFIER": torch.tensor(mob_x, dtype=torch.float32),
        "INSTITUTION": torch.tensor(inst_x, dtype=torch.float32),
    }
    return node_x, node_maps
