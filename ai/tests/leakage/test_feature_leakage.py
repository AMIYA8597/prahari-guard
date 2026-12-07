"""Automated temporal, future-edge, and post-investigation label leakage tests."""

from __future__ import annotations

from datetime import timedelta

import pandas as pd

from ai.features.graph.graph_stats import compute_graph_statistics
from ai.features.mule.builder import build_mule_feature_dataset
from ai.features.payer.builder import build_offline_payer_feature_dataset
from ai.features.versioning import (
    MULE_GRAPH_STAT_FEATURES,
    MULE_MODEL_TABULAR_FEATURES,
    PAYER_MODEL_NUMERIC_FEATURES,
)
from ai.simulation.scamworld.generator import ScamWorldConfig, generate_scamworld_dataset


def test_no_future_transaction_leakage_in_payer_features() -> None:
    """Appending or mutating future transactions must NOT alter earlier transaction feature rows."""
    ds = generate_scamworld_dataset(ScamWorldConfig(seed=42, num_accounts=80, num_days=10))
    cutoff = ds.config.start_ts + timedelta(days=5)

    txns_early = ds.transactions_df[ds.transactions_df["event_ts"] <= cutoff].copy()
    feat_early = build_offline_payer_feature_dataset(
        txns_early, ds.accounts_df, include_payee_risk_snapshot=True
    )
    feat_full = build_offline_payer_feature_dataset(
        ds.transactions_df, ds.accounts_df, include_payee_risk_snapshot=True
    )

    merged = feat_early.merge(feat_full, on="txn_id", suffixes=("_early", "_full"))
    assert len(merged) == len(feat_early)
    for col in PAYER_MODEL_NUMERIC_FEATURES:
        s1 = pd.to_numeric(merged[f"{col}_early"], errors="coerce")
        s2 = pd.to_numeric(merged[f"{col}_full"], errors="coerce")
        assert s1.equals(s2), f"Future transaction leaked into payer feature {col!r}"


def test_no_future_edge_or_label_leakage_in_mule_and_graph_features() -> None:
    """Injecting future txns, relationships, or labels must not alter cutoff features."""
    ds = generate_scamworld_dataset(ScamWorldConfig(seed=42, num_accounts=80, num_days=10))
    cutoff = ds.config.start_ts + timedelta(days=5)

    mule_base = build_mule_feature_dataset(
        txns_df=ds.transactions_df,
        accounts_df=ds.accounts_df,
        rels_df=ds.relationships_df,
        cutoff_ts=cutoff,
    )
    graph_base = compute_graph_statistics(
        txns_df=ds.transactions_df,
        accounts_df=ds.accounts_df,
        rels_df=ds.relationships_df,
        cutoff_ts=cutoff,
    )

    # Inject blatant future transaction + future device edge + future observed mule status
    future_ts = cutoff + timedelta(hours=12)
    extra_txn = ds.transactions_df.iloc[[0]].copy()
    extra_txn["txn_id"] = "FUTURE_LEAK_TXN"
    extra_txn["event_ts"] = future_ts
    extra_txn["amount_paise"] = 99_999_999

    extra_rel = pd.DataFrame(
        [
            {
                "src_type": "ACCOUNT",
                "src_id": ds.accounts_df["account_ref"].iloc[0],
                "rel_type": "USED_DEVICE",
                "dst_type": "DEVICE",
                "dst_id": "DEV_FUTURE_LEAK",
                "first_seen_ts": future_ts,
                "last_seen_ts": future_ts,
                "confidence": 1.0,
                "provenance": "leak_probe",
            },
            {
                "src_type": "ACCOUNT",
                "src_id": ds.accounts_df["account_ref"].iloc[1],
                "rel_type": "USED_DEVICE",
                "dst_type": "DEVICE",
                "dst_id": "DEV_FUTURE_LEAK",
                "first_seen_ts": future_ts,
                "last_seen_ts": future_ts,
                "confidence": 1.0,
                "provenance": "leak_probe",
            },
        ]
    )

    accts_mut = ds.accounts_df.copy()
    accts_mut.loc[0, "observed_status"] = "CONFIRMED_MULE"
    accts_mut.loc[0, "observed_at"] = future_ts

    txns_mut = pd.concat([ds.transactions_df, extra_txn], ignore_index=True)
    rels_mut = pd.concat([ds.relationships_df, extra_rel], ignore_index=True)

    mule_mut = build_mule_feature_dataset(
        txns_df=txns_mut,
        accounts_df=accts_mut,
        rels_df=rels_mut,
        cutoff_ts=cutoff,
    )
    graph_mut = compute_graph_statistics(
        txns_df=txns_mut,
        accounts_df=accts_mut,
        rels_df=rels_mut,
        cutoff_ts=cutoff,
    )

    for col in MULE_MODEL_TABULAR_FEATURES:
        assert mule_base[col].equals(mule_mut[col]), f"Leakage detected in mule feature {col!r}"
    for col in MULE_GRAPH_STAT_FEATURES:
        assert graph_base[col].equals(graph_mut[col]), f"Leakage detected in graph feature {col!r}"


def test_target_labels_excluded_from_model_feature_lists() -> None:
    forbidden = {
        "ground_truth_label",
        "observed_label",
        "observed_at",
        "y_app_scam",
        "is_mule_account",
        "mule_typology",
        "investigation_status",
        "payer_account_ref",
        "payee_ref",
        "txn_id",
    }
    all_model_cols = (
        set(PAYER_MODEL_NUMERIC_FEATURES) | set(MULE_MODEL_TABULAR_FEATURES) | set(MULE_GRAPH_STAT_FEATURES)
    )
    assert forbidden.isdisjoint(all_model_cols)
