"""Heterogeneous Graph Attention Network (GAT) using PyTorch Geometric HeteroConv + GATConv."""

from __future__ import annotations

import torch
import torch.nn as nn
import torch.nn.functional as fn
from torch_geometric.data import HeteroData
from torch_geometric.nn import GATConv, HeteroConv


class HeteroGAT(nn.Module):
    """2-layer heterogeneous GAT with multi-head attention and residual projections."""

    def __init__(
        self,
        *,
        node_in_dims: dict[str, int],
        edge_types: list[tuple[str, str, str]],
        hidden_channels: int = 32,
        out_channels: int = 32,
        heads: int = 4,
        dropout: float = 0.2,
        attention_dropout: float = 0.1,
    ) -> None:
        super().__init__()
        self.hidden_channels = hidden_channels
        self.out_channels = out_channels
        self.dropout = dropout
        per_head = max(4, hidden_channels // heads)
        layer1_dim = per_head * heads

        self.in_proj = nn.ModuleDict({nt: nn.Linear(dim, layer1_dim) for nt, dim in node_in_dims.items()})
        self.conv1 = HeteroConv(
            {
                et: GATConv(
                    (-1, -1),
                    per_head,
                    heads=heads,
                    concat=True,
                    add_self_loops=False,
                    dropout=attention_dropout,
                )
                for et in edge_types
            },
            aggr="sum",
        )
        self.norm1 = nn.ModuleDict({nt: nn.LayerNorm(layer1_dim) for nt in node_in_dims})
        self.conv2 = HeteroConv(
            {
                et: GATConv(
                    (-1, -1),
                    out_channels,
                    heads=1,
                    concat=False,
                    add_self_loops=False,
                    dropout=attention_dropout,
                )
                for et in edge_types
            },
            aggr="sum",
        )
        self.skip2 = nn.ModuleDict({nt: nn.Linear(layer1_dim, out_channels) for nt in node_in_dims})
        self.classifier = nn.Linear(out_channels, 1)

    def encode(self, data: HeteroData) -> dict[str, torch.Tensor]:
        h0 = {nt: fn.elu(self.in_proj[nt](data[nt].x)) for nt in data.node_types}
        ei_dict = {et: data[et].edge_index for et in data.edge_types}

        conv1_out = self.conv1(h0, ei_dict)
        h1: dict[str, torch.Tensor] = {}
        for nt, base in h0.items():
            agg = conv1_out.get(nt)
            combined = base + agg if agg is not None else base
            h1[nt] = fn.dropout(fn.elu(self.norm1[nt](combined)), p=self.dropout, training=self.training)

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
