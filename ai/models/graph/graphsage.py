"""Heterogeneous GraphSAGE model using PyTorch Geometric HeteroConv + SAGEConv."""

from __future__ import annotations

import torch
import torch.nn as nn
import torch.nn.functional as fn
from torch_geometric.data import HeteroData
from torch_geometric.nn import HeteroConv, SAGEConv


class HeteroGraphSAGE(nn.Module):
    """2-layer heterogeneous GraphSAGE with per-node-type projections and skip residuals."""

    def __init__(
        self,
        *,
        node_in_dims: dict[str, int],
        edge_types: list[tuple[str, str, str]],
        hidden_channels: int = 64,
        out_channels: int = 32,
        aggr: str = "mean",
        dropout: float = 0.2,
    ) -> None:
        super().__init__()
        self.hidden_channels = hidden_channels
        self.out_channels = out_channels
        self.dropout = dropout

        self.in_proj = nn.ModuleDict(
            {nt: nn.Linear(dim, hidden_channels) for nt, dim in node_in_dims.items()}
        )
        self.conv1 = HeteroConv(
            {et: SAGEConv((-1, -1), hidden_channels, aggr=aggr) for et in edge_types},
            aggr="sum",
        )
        self.norm1 = nn.ModuleDict({nt: nn.LayerNorm(hidden_channels) for nt in node_in_dims})
        self.conv2 = HeteroConv(
            {et: SAGEConv((-1, -1), out_channels, aggr=aggr) for et in edge_types},
            aggr="sum",
        )
        self.skip2 = nn.ModuleDict({nt: nn.Linear(hidden_channels, out_channels) for nt in node_in_dims})
        self.classifier = nn.Linear(out_channels, 1)

    def encode(self, data: HeteroData) -> dict[str, torch.Tensor]:
        h0 = {nt: fn.relu(self.in_proj[nt](data[nt].x)) for nt in data.node_types}
        ei_dict = {et: data[et].edge_index for et in data.edge_types}

        conv1_out = self.conv1(h0, ei_dict)
        h1: dict[str, torch.Tensor] = {}
        for nt, base in h0.items():
            agg = conv1_out.get(nt)
            combined = base + agg if agg is not None else base
            h1[nt] = fn.dropout(fn.relu(self.norm1[nt](combined)), p=self.dropout, training=self.training)

        conv2_out = self.conv2(h1, ei_dict)
        h2: dict[str, torch.Tensor] = {}
        for nt, base in h1.items():
            proj = self.skip2[nt](base)
            agg = conv2_out.get(nt)
            h2[nt] = proj + agg if agg is not None else proj
        return h2

    def forward(self, data: HeteroData) -> torch.Tensor:
        emb = self.encode(data)["ACCOUNT"]
        out: torch.Tensor = self.classifier(emb).squeeze(-1)
        return out
