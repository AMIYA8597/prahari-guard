"""Base protocol & projection helpers for heterogeneous GNN encoders."""

from __future__ import annotations

from typing import Protocol

import torch
from torch_geometric.data import HeteroData


class HeteroEncoderProtocol(Protocol):
    out_channels: int

    def encode(self, data: HeteroData) -> dict[str, torch.Tensor]: ...

    def forward(self, data: HeteroData) -> torch.Tensor: ...
