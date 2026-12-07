"""Concept drift monitoring handling delayed scam/mule ground-truth labels."""

from __future__ import annotations

from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field
from sklearn.metrics import average_precision_score

from ai.evaluation.metrics import recall_at_alert_budget


class ConceptDriftReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["NORMAL", "WATCH", "DEGRADED", "CRITICAL", "LABELS_UNAVAILABLE"]
    labeled_count: int = Field(ge=0)
    positive_count: int = Field(ge=0)
    reference_pr_auc: float | None = None
    current_pr_auc: float | None = None
    pr_auc_drop: float | None = None
    reference_recall_at_5pct: float | None = None
    current_recall_at_5pct: float | None = None
    message: str


def evaluate_concept_drift(
    y_true: np.ndarray | None,
    y_prob: np.ndarray | None,
    *,
    reference_pr_auc: float,
    reference_recall_at_5pct: float | None = None,
    watch_drop: float = 0.03,
    degraded_drop: float = 0.07,
    critical_drop: float = 0.12,
    min_labeled_rows: int = 30,
) -> ConceptDriftReport:
    """Compare matured-label PR-AUC and Recall@5% against validation baseline."""
    if y_true is None or y_prob is None:
        return ConceptDriftReport(
            status="LABELS_UNAVAILABLE",
            labeled_count=0,
            positive_count=0,
            reference_pr_auc=round(reference_pr_auc, 6),
            reference_recall_at_5pct=reference_recall_at_5pct,
            message="Delayed fraud confirmation labels unavailable; concept drift deferred.",
        )

    yt_arr = np.asarray(y_true, dtype=float)
    yp_arr = np.asarray(y_prob, dtype=float)
    valid = np.isfinite(yt_arr) & np.isfinite(yp_arr)
    yt = yt_arr[valid].astype(int)
    yp = np.clip(yp_arr[valid], 0.0, 1.0)
    pos = int(np.sum(yt == 1))

    if len(yt) < min_labeled_rows or pos == 0 or pos == len(yt):
        return ConceptDriftReport(
            status="LABELS_UNAVAILABLE",
            labeled_count=len(yt),
            positive_count=pos,
            reference_pr_auc=round(reference_pr_auc, 6),
            reference_recall_at_5pct=reference_recall_at_5pct,
            message=f"Insufficient matured labels ({len(yt)} rows, {pos} positives) for PR-AUC estimation.",
        )

    cur_pr_auc = float(average_precision_score(yt, yp))
    cur_rec5 = float(recall_at_alert_budget(yt, yp, 0.05))
    drop = float(reference_pr_auc - cur_pr_auc)

    status: Literal["NORMAL", "WATCH", "DEGRADED", "CRITICAL"] = "NORMAL"
    if drop >= critical_drop:
        status = "CRITICAL"
    elif drop >= degraded_drop:
        status = "DEGRADED"
    elif drop >= watch_drop:
        status = "WATCH"

    return ConceptDriftReport(
        status=status,
        labeled_count=len(yt),
        positive_count=pos,
        reference_pr_auc=round(reference_pr_auc, 6),
        current_pr_auc=round(cur_pr_auc, 6),
        pr_auc_drop=round(drop, 6),
        reference_recall_at_5pct=(
            round(reference_recall_at_5pct, 6) if reference_recall_at_5pct is not None else None
        ),
        current_recall_at_5pct=round(cur_rec5, 6),
        message=f"Concept drift check completed on {len(yt)} matured outcomes ({pos} fraud).",
    )
