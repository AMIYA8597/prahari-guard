"""Model comparison helpers across tabular and graph experiments."""

from __future__ import annotations

from typing import Any


def rank_models_by_pr_auc(
    results: dict[str, dict[str, Any]],
    *,
    metric_key: str = "pr_auc",
) -> list[tuple[str, float]]:
    """Return models sorted descending by PR-AUC (never accuracy)."""
    ranked = [(name, float(metrics.get(metric_key, 0.0))) for name, metrics in results.items()]
    return sorted(ranked, key=lambda kv: -kv[1])
