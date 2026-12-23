"""Heterogeneous PyTorch Geometric HeteroData graph builder with versioned manifests."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd
import torch
from torch_geometric.data import HeteroData

from ai.features.graph.edge_features import build_hetero_edges
from ai.features.graph.graph_validation import validate_hetero_graph
from ai.features.graph.node_features import build_hetero_node_features
from ai.reproducibility import AI_ROOT, sha256_file


@dataclass(slots=True)
class BuiltHeteroGraph:
    data: HeteroData
    node_maps: dict[str, dict[str, int]]
    cutoff_ts: datetime
    graph_version: str
    manifest: dict[str, Any]
    max_edge_ts: datetime | None = None


def build_heterogeneous_graph(
    *,
    txns_df: pd.DataFrame,
    accounts_df: pd.DataFrame,
    rels_df: pd.DataFrame,
    cutoff_ts: datetime,
    graph_version: str = "hetero-graph-v1",
    dataset_version: str = "scamworld-v1",
    save_dir: str | Path | None = None,
) -> BuiltHeteroGraph:
    """Construct, validate, and optionally persist a versioned HeteroData snapshot."""
    node_x, node_maps = build_hetero_node_features(
        txns_df=txns_df,
        accounts_df=accounts_df,
        rels_df=rels_df,
        cutoff_ts=cutoff_ts,
    )
    edge_indices, edge_attrs, max_edge_ts = build_hetero_edges(
        txns_df=txns_df,
        accounts_df=accounts_df,
        rels_df=rels_df,
        node_maps=node_maps,
        cutoff_ts=cutoff_ts,
    )

    data = HeteroData()
    for ntype, x in node_x.items():
        data[ntype].x = x
        data[ntype].num_nodes = x.shape[0]

    # Attach ACCOUNT labels mapped by account_ref order
    acct_order = sorted(node_maps["ACCOUNT"].keys(), key=lambda k: node_maps["ACCOUNT"][k])
    label_map = accounts_df.set_index("account_ref")["is_mule_account"].to_dict()
    y_acct = torch.tensor([int(label_map.get(a, 0)) for a in acct_order], dtype=torch.long)
    data["ACCOUNT"].y = y_acct

    for etype, ei in edge_indices.items():
        data[etype].edge_index = ei
        if etype in edge_attrs:
            data[etype].edge_attr = edge_attrs[etype]

    errs = validate_hetero_graph(data, cutoff_ts=cutoff_ts, max_observed_edge_ts=max_edge_ts)
    if errs:
        msg = f"HeteroData validation failed: {errs}"
        raise ValueError(msg)

    manifest: dict[str, Any] = {
        "graph_version": graph_version,
        "dataset_version": dataset_version,
        "cutoff_ts": cutoff_ts.isoformat(),
        "created_at": datetime.now(UTC).isoformat(),
        "node_counts": {nt: int(data[nt].num_nodes) for nt in data.node_types},
        "edge_counts": {"__".join(et): int(data[et].edge_index.shape[1]) for et in data.edge_types},
        "account_feature_dim": int(data["ACCOUNT"].x.shape[1]),
        "positive_accounts": int(y_acct.sum().item()),
        "max_edge_ts": max_edge_ts.isoformat() if max_edge_ts is not None else None,
    }

    if save_dir is not None:
        out_base = Path(save_dir)
        out_base.mkdir(parents=True, exist_ok=True)
        pt_path = out_base / f"{graph_version}.pt"
        torch.save(data, pt_path)
        manifest["artifact_path"] = str(pt_path)
        manifest["artifact_sha256"] = sha256_file(pt_path)
        m_path = out_base / f"{graph_version}.manifest.json"
        m_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    return BuiltHeteroGraph(
        data=data,
        node_maps=node_maps,
        cutoff_ts=cutoff_ts,
        graph_version=graph_version,
        manifest=manifest,
        max_edge_ts=max_edge_ts,
    )


def build_default_graph_save_dir() -> Path:
    return AI_ROOT / "artifacts" / "encoders"
