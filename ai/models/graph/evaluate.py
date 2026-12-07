"""Node-level evaluation metrics for GraphSAGE vs GAT comparison."""

from __future__ import annotations

from typing import Any

import numpy as np

from ai.evaluation.metrics import compute_classification_metrics


def evaluate_graph_node_predictions(
    *,
    y_true: np.ndarray,
    probs: np.ndarray,
    train_seconds: float,
    extraction_seconds: float,
    peak_rss_mb: float,
    threshold: float = 0.5,
) -> dict[str, Any]:
    """Combine node PR-AUC / alert-budget metrics with runtime & memory benchmarks."""
    m = compute_classification_metrics(y_true, probs, threshold=threshold)
    m["train_seconds"] = train_seconds
    m["extraction_seconds"] = extraction_seconds
    m["peak_rss_mb"] = peak_rss_mb
    return m
