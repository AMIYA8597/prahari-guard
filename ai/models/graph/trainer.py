"""CPU-friendly GNN training pipeline with split isolation, runtime/memory metrics, and MLflow logging."""

from __future__ import annotations

from dataclasses import dataclass
from time import perf_counter
from typing import Literal

import numpy as np
import psutil
import torch
import torch.nn as nn
from sklearn.metrics import average_precision_score
from torch_geometric.data import HeteroData

from ai.models.graph.gat import HeteroGAT
from ai.models.graph.graphsage import HeteroGraphSAGE
from ai.reproducibility import log_mlflow_experiment, set_global_seed


@dataclass(slots=True)
class GraphTrainingResult:
    model_type: Literal["GRAPHSAGE", "GAT"]
    model_version: str
    model: nn.Module
    train_seconds: float
    peak_rss_mb: float
    val_pr_auc: float
    test_pr_auc: float
    test_probs: np.ndarray
    all_probs: np.ndarray


def train_hetero_gnn(
    *,
    data: HeteroData,
    train_mask: torch.Tensor,
    val_mask: torch.Tensor,
    test_mask: torch.Tensor,
    model_type: Literal["GRAPHSAGE", "GAT"],
    model_version: str,
    epochs: int = 35,
    lr: float = 0.003,
    weight_decay: float = 1e-4,
    hidden_channels: int = 64,
    out_channels: int = 32,
    heads: int = 4,
    seed: int = 42,
    log_mlflow: bool = False,
    tracking_uri: str | None = None,
    early_stopping: bool = True,
) -> GraphTrainingResult:
    """Train GraphSAGE or GAT strictly on train_mask, early-stop on val_mask, evaluate on test_mask.

    With ``early_stopping=False`` the val labels are never read and the final-epoch weights are kept.
    The hybrid stacker uses that mode so the validation split stays untouched until variant selection.
    """
    set_global_seed(seed)
    node_in_dims = {nt: int(data[nt].x.shape[1]) for nt in data.node_types}
    edge_types = list(data.edge_types)

    if model_type == "GRAPHSAGE":
        model: nn.Module = HeteroGraphSAGE(
            node_in_dims=node_in_dims,
            edge_types=edge_types,
            hidden_channels=hidden_channels,
            out_channels=out_channels,
        )
    else:
        model = HeteroGAT(
            node_in_dims=node_in_dims,
            edge_types=edge_types,
            hidden_channels=hidden_channels,
            out_channels=out_channels,
            heads=heads,
        )

    y = data["ACCOUNT"].y.float()
    y_train = y[train_mask]
    n_pos = max(1.0, float(y_train.sum().item()))
    n_neg = max(1.0, float((y_train == 0).sum().item()))
    pos_weight = torch.tensor([n_neg / n_pos], dtype=torch.float32)

    criterion = nn.BCEWithLogitsLoss(pos_weight=pos_weight)
    optimizer = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=weight_decay)

    # Materialize any PyG lazy linear weights via one forward pass before cloning state_dict
    model.eval()
    with torch.no_grad():
        _ = model(data)
    best_state: dict[str, torch.Tensor] = {k: v.clone() for k, v in model.state_dict().items()}
    best_val_pr = -1.0

    t0 = perf_counter()
    for _epoch in range(epochs):
        model.train()
        optimizer.zero_grad()
        logits = model(data)
        loss = criterion(logits[train_mask], y[train_mask])
        loss.backward()
        optimizer.step()

        if not early_stopping:
            continue
        model.eval()
        with torch.no_grad():
            val_probs = torch.sigmoid(model(data)[val_mask]).cpu().numpy()
            val_y = y[val_mask].cpu().numpy().astype(int)
            val_pr = float(average_precision_score(val_y, val_probs)) if len(np.unique(val_y)) >= 2 else 0.0
            if val_pr >= best_val_pr:
                best_val_pr = val_pr
                best_state = {k: v.clone() for k, v in model.state_dict().items()}

    train_secs = perf_counter() - t0
    if early_stopping:
        model.load_state_dict(best_state)
    else:
        best_val_pr = float("nan")
    model.eval()
    with torch.no_grad():
        all_probs = torch.sigmoid(model(data)).cpu().numpy()
    test_probs = all_probs[test_mask.cpu().numpy()]
    test_y = y[test_mask].cpu().numpy().astype(int)
    test_pr = float(average_precision_score(test_y, test_probs)) if len(np.unique(test_y)) >= 2 else 0.0

    rss_mb = float(psutil.Process().memory_info().rss) / (1024.0 * 1024.0)

    if log_mlflow:
        log_mlflow_experiment(
            experiment_name="prahari-graph-ml",
            run_name=f"{model_version}-seed{seed}",
            params={
                "model_type": model_type,
                "model_version": model_version,
                "epochs": epochs,
                "hidden_channels": hidden_channels,
                "out_channels": out_channels,
                "seed": seed,
            },
            metrics={
                "val_pr_auc": best_val_pr,
                "test_pr_auc": test_pr,
                "train_seconds": train_secs,
                "peak_rss_mb": rss_mb,
            },
            tags={"milestone": "M8", "kind": "GRAPH_ENCODER"},
            tracking_uri=tracking_uri,
        )

    return GraphTrainingResult(
        model_type=model_type,
        model_version=model_version,
        model=model,
        train_seconds=round(train_secs, 4),
        peak_rss_mb=round(rss_mb, 2),
        val_pr_auc=best_val_pr,
        test_pr_auc=test_pr,
        test_probs=np.asarray(test_probs, dtype=float),
        all_probs=np.asarray(all_probs, dtype=float),
    )


def predict_account_probs(model: nn.Module, data: HeteroData) -> np.ndarray:
    """Score every ACCOUNT node of ``data`` (which may be a later-cutoff graph than the one trained on)."""
    model.eval()
    with torch.no_grad():
        return np.asarray(torch.sigmoid(model(data)).cpu().numpy(), dtype=float)
