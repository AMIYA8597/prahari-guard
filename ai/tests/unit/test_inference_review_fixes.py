"""Regression tests for the 2026-12-13 review of ai/ evaluation and inference code."""

from __future__ import annotations

import numpy as np

from ai.evaluation.metrics import recall_at_max_fpr
from ai.inference.monitoring import MAX_LATENCY_SAMPLES, InferenceLatencyTracker


def test_recall_at_max_fpr_never_exceeds_the_false_positive_budget_with_ties() -> None:
    # 10 negatives; max_fpr=0.1 allows exactly 1 false positive. Three negatives tie at 0.9.
    y_true = np.array([0] * 10 + [1, 1])
    y_score = np.array([0.9, 0.9, 0.9, 0.5, 0.4, 0.3, 0.2, 0.1, 0.05, 0.01, 0.95, 0.9])
    recall = recall_at_max_fpr(y_true, y_score, max_fpr=0.1)
    cutoff_hits = y_score > 0.9
    assert int(np.sum(cutoff_hits & (y_true == 0))) <= 1
    # Only the 0.95 positive clears the strict cutoff; ">=" used to report 1.0 here.
    assert recall == 0.5


def test_recall_at_zero_fpr_flags_no_negatives() -> None:
    y_true = np.array([0, 0, 1, 1])
    y_score = np.array([0.8, 0.2, 0.9, 0.7])
    assert recall_at_max_fpr(y_true, y_score, max_fpr=0.0) == 0.5


def test_latency_tracker_is_bounded() -> None:
    tracker = InferenceLatencyTracker()
    for i in range(MAX_LATENCY_SAMPLES + 500):
        tracker.record(float(i))
    assert len(tracker.samples_ms) == MAX_LATENCY_SAMPLES
    assert tracker.total_count == MAX_LATENCY_SAMPLES + 500
    assert min(tracker.samples_ms) == 500.0  # oldest samples dropped, recent ones kept


def test_psi_detects_a_rare_binary_flag_becoming_common() -> None:
    from ai.monitoring.data_drift import compute_psi

    ref = np.array([1] * 10 + [0] * 990, dtype=float)  # 1% prevalence
    cur = np.array([1] * 500 + [0] * 500, dtype=float)  # 50% prevalence
    assert compute_psi(ref, cur) > 0.25  # quantile bins used to report exactly 0.0
    assert compute_psi(ref, ref.copy()) == 0.0
