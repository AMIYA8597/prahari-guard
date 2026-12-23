"""Fintech-grade imbalanced fraud evaluation metrics (PR-AUC, alert-budget recall, FP/1k)."""

from __future__ import annotations

from typing import Any

import numpy as np
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)

from ai.calibration.evaluation import expected_calibration_error


def _safe_div(num: float, den: float) -> float:
    return float(num) / float(den) if den > 0 else 0.0


def recall_at_alert_budget(y_true: np.ndarray, y_score: np.ndarray, budget_frac: float) -> float:
    """Compute recall when flagging only the top `budget_frac` highest-scoring items."""
    n = len(y_true)
    pos = int(np.sum(y_true))
    if n == 0 or pos == 0:
        return 0.0
    k = max(1, int(np.ceil(n * budget_frac)))
    top_idx = np.argsort(-y_score, kind="mergesort")[:k]
    return float(np.sum(y_true[top_idx])) / float(pos)


def precision_at_k(y_true: np.ndarray, y_score: np.ndarray, k: int) -> float:
    """Compute precision among the top K highest-scoring items."""
    if len(y_true) == 0 or k <= 0:
        return 0.0
    k_eff = min(k, len(y_true))
    top_idx = np.argsort(-y_score, kind="mergesort")[:k_eff]
    return float(np.mean(y_true[top_idx]))


def recall_at_max_fpr(y_true: np.ndarray, y_score: np.ndarray, max_fpr: float) -> float:
    """Compute maximum recall achievable while keeping legitimate FPR <= max_fpr."""
    neg_mask = y_true == 0
    pos_total = int(np.sum(y_true == 1))
    if pos_total == 0 or int(np.sum(neg_mask)) == 0:
        return 0.0
    neg_scores = np.sort(y_score[neg_mask])[::-1]
    max_fp = int(np.floor(max_fpr * len(neg_scores)))
    cutoff = float(neg_scores[min(max_fp, len(neg_scores) - 1)]) if max_fp < len(neg_scores) else -1.0
    # Strictly above the (max_fp+1)-th highest negative: at most max_fp negatives are flagged even
    # with ties (">=" flagged at least max_fp+1, overstating recall at the target FPR).
    preds = y_score > cutoff
    return float(np.sum((y_true == 1) & preds)) / float(pos_total)


def compute_classification_metrics(
    y_true: np.ndarray | list[int],
    y_score: np.ndarray | list[float],
    *,
    threshold: float = 0.5,
    amounts_paise: np.ndarray | None = None,
    is_hard_negative: np.ndarray | None = None,
) -> dict[str, Any]:
    """Compute complete imbalanced fraud classification and synthetic operational metrics."""
    yt = np.asarray(y_true, dtype=int)
    ys = np.clip(np.asarray(y_score, dtype=float), 0.0, 1.0)
    preds = (ys >= threshold).astype(int)

    has_both = len(np.unique(yt)) >= 2
    pr_auc = float(average_precision_score(yt, ys)) if has_both else 0.0
    roc_auc = float(roc_auc_score(yt, ys)) if has_both else 0.5
    brier = float(brier_score_loss(yt, ys)) if len(yt) > 0 else 0.0
    ece = float(expected_calibration_error(yt, ys, n_bins=10))

    legit_mask = yt == 0
    fraud_mask = yt == 1
    n_legit = int(np.sum(legit_mask))
    n_fraud = int(np.sum(fraud_mask))
    fp = int(np.sum(legit_mask & (preds == 1)))
    tp = int(np.sum(fraud_mask & (preds == 1)))

    fp_per_1k = _safe_div(fp * 1000.0, n_legit)
    metrics: dict[str, Any] = {
        "n_samples": len(yt),
        "n_positives": n_fraud,
        "positive_rate": _safe_div(n_fraud, len(yt)),
        "threshold": float(threshold),
        "pr_auc": pr_auc,
        "roc_auc": roc_auc,
        "precision": float(precision_score(yt, preds, zero_division=0)),
        "recall": float(recall_score(yt, preds, zero_division=0)),
        "f1": float(f1_score(yt, preds, zero_division=0)),
        "brier_score": brier,
        "ece": ece,
        "fp_per_1k_legit": fp_per_1k,
        "customer_friction_rate": _safe_div(fp, n_legit),
        "recall_at_0_5pct_budget": recall_at_alert_budget(yt, ys, 0.005),
        "recall_at_1pct_budget": recall_at_alert_budget(yt, ys, 0.01),
        "recall_at_2pct_budget": recall_at_alert_budget(yt, ys, 0.02),
        "recall_at_5pct_budget": recall_at_alert_budget(yt, ys, 0.05),
        "recall_at_1pct_fpr": recall_at_max_fpr(yt, ys, 0.01),
        "precision_at_25": precision_at_k(yt, ys, 25),
        "precision_at_50": precision_at_k(yt, ys, 50),
        "simulated_scams_intercepted": tp,
        "legitimate_payments_interrupted": fp,
    }

    if is_hard_negative is not None:
        hn_mask = np.asarray(is_hard_negative, dtype=bool) & legit_mask
        n_hn = int(np.sum(hn_mask))
        hn_fp = int(np.sum(hn_mask & (preds == 1)))
        metrics["hard_negative_count"] = n_hn
        metrics["hard_negative_fp_count"] = hn_fp
        metrics["hard_negative_fpr"] = _safe_div(hn_fp, n_hn)

    if amounts_paise is not None:
        amts = np.asarray(amounts_paise, dtype=np.float64)
        metrics["synthetic_scam_inr_intercepted"] = float(np.sum(amts[fraud_mask & (preds == 1)]) / 100.0)
        metrics["synthetic_fp_inr_interrupted"] = float(np.sum(amts[legit_mask & (preds == 1)]) / 100.0)

    return metrics
