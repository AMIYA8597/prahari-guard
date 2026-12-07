"""Temporal snapshot sequence helper for time-aware graph experiments."""

from __future__ import annotations

from datetime import datetime, timedelta

import pandas as pd

from ai.features.graph.graph_builder import BuiltHeteroGraph, build_heterogeneous_graph


def build_temporal_graph_snapshots(
    *,
    txns_df: pd.DataFrame,
    accounts_df: pd.DataFrame,
    rels_df: pd.DataFrame,
    start_ts: datetime,
    cutoff_days: list[int],
    dataset_version: str = "scamworld-v1",
) -> list[BuiltHeteroGraph]:
    """Build strictly chronological HeteroData snapshots at each specified day offset."""
    snapshots: list[BuiltHeteroGraph] = []
    for d in sorted(cutoff_days):
        c_ts = start_ts + timedelta(days=d)
        snapshots.append(
            build_heterogeneous_graph(
                txns_df=txns_df,
                accounts_df=accounts_df,
                rels_df=rels_df,
                cutoff_ts=c_ts,
                graph_version=f"hetero-graph-d{d}",
                dataset_version=dataset_version,
            )
        )
    return snapshots
