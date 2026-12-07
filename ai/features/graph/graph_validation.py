"""Validation checks for PyTorch Geometric HeteroData snapshots."""

from __future__ import annotations

from datetime import datetime

import torch
from torch_geometric.data import HeteroData


def validate_hetero_graph(
    data: HeteroData,
    *,
    cutoff_ts: datetime,
    max_observed_edge_ts: datetime | None,
) -> list[str]:
    """Verify node/edge types, tensor finiteness, index bounds, and temporal cutoff compliance."""
    errors: list[str] = []
    required_nodes = ("ACCOUNT", "DEVICE", "MOBILE_IDENTIFIER", "INSTITUTION")
    for ntype in required_nodes:
        if ntype not in data.node_types:
            errors.append(f"Missing node type: {ntype}")
            continue
        x = data[ntype].x
        if x is None or not torch.isfinite(x).all():
            errors.append(f"Non-finite node features for {ntype}")

    for etype in data.edge_types:
        ei = data[etype].edge_index
        if ei.ndim != 2 or ei.shape[0] != 2:
            errors.append(f"Malformed edge_index shape for {etype}: {ei.shape}")
            continue
        src_type, _, dst_type = etype
        n_src = data[src_type].num_nodes
        n_dst = data[dst_type].num_nodes
        if ei.numel() > 0:
            if int(ei[0].max()) >= n_src or int(ei[0].min()) < 0:
                errors.append(f"Out-of-bounds src index in {etype}")
            if int(ei[1].max()) >= n_dst or int(ei[1].min()) < 0:
                errors.append(f"Out-of-bounds dst index in {etype}")
            # Check for duplicate edges
            pairs = set(zip(ei[0].tolist(), ei[1].tolist(), strict=True))
            if len(pairs) != ei.shape[1]:
                errors.append(f"Duplicate edges detected in {etype}")

    if max_observed_edge_ts is not None and max_observed_edge_ts > cutoff_ts:
        errors.append(
            f"Temporal leakage: max edge ts {max_observed_edge_ts.isoformat()} > "
            f"cutoff {cutoff_ts.isoformat()}"
        )

    return errors
