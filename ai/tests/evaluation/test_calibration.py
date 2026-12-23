"""Calibration and evaluation metrics tests (Milestone 5 & 6)."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from ai.calibration.calibrator import ProbabilityCalibrator, fit_and_compare_calibrators
from ai.calibration.evaluation import expected_calibration_error, reliability_curve_bins
from ai.evaluation.metrics import compute_classification_metrics
from ai.evaluation.temporal_evaluation import temporal_train_val_cal_test_split
from ai.evaluation.threshold_analysis import select_threshold_profiles


def test_calibration_fit_compare_save_and_ece(tmp_path: Path) -> None:
    rng = np.random.default_rng(7)
    raw = np.clip(rng.beta(2.0, 5.0, size=300), 0.01, 0.99)
    # True probability is nonlinear monotonic transformation of raw
    y = (rng.random(300) < (raw**1.6)).astype(int)

    cal_path = tmp_path / "cal.pkl"
    _cal, meta, cmp_dict = fit_and_compare_calibrators(
        raw_cal=raw,
        y_cal=y,
        model_version="test-m1",
        dataset_version="test-ds1",
        calibrator_version="cal-v1",
        save_path=cal_path,
    )
    assert meta.method in ("isotonic", "sigmoid")
    # Keys name where each score was measured: both candidates are compared out-of-fold.
    assert "uncalibrated_cal" in cmp_dict
    assert "isotonic_oof" in cmp_dict
    assert "sigmoid_oof" in cmp_dict
    assert meta.evaluation_split == "calibration_out_of_fold"
    assert cal_path.exists()

    loaded = ProbabilityCalibrator.load(cal_path, expected_sha256=meta.calibrator_sha256)
    preds = loaded.predict_proba(raw)
    assert np.all((preds >= 0.0) & (preds <= 1.0))

    bins = reliability_curve_bins(y, preds, n_bins=5)
    assert len(bins) == 5
    ece = expected_calibration_error(y, preds, n_bins=5)
    assert 0.0 <= ece <= 1.0


def test_metrics_and_threshold_profiles() -> None:
    y = np.array([0, 0, 0, 0, 0, 0, 1, 1, 0, 1])
    scores = np.array([0.05, 0.1, 0.2, 0.3, 0.15, 0.7, 0.85, 0.9, 0.02, 0.6])
    hn = np.array([False, True, False, True, False, True, False, False, False, False])
    amts = np.array([10000] * 10)

    m = compute_classification_metrics(y, scores, threshold=0.5, amounts_paise=amts, is_hard_negative=hn)
    assert m["pr_auc"] > 0.8
    assert m["hard_negative_count"] == 3
    assert m["hard_negative_fp_count"] == 1

    profiles = select_threshold_profiles(y, scores, alert_budget_frac=0.2, max_fp_per_1k=100.0)
    assert len(profiles) == 3
    assert all(0.0 < p.threshold < 1.0 for p in profiles)


def test_temporal_split_strict_ordering() -> None:
    import pandas as pd

    df = pd.DataFrame(
        {
            "event_ts": pd.date_range("2026-11-01", periods=100, freq="h", tz="UTC"),
            "val": range(100),
        }
    )
    splits = temporal_train_val_cal_test_split(df)
    assert splits.train["event_ts"].max() < splits.val["event_ts"].min()
    assert splits.val["event_ts"].max() < splits.cal["event_ts"].min()
    assert splits.cal["event_ts"].max() < splits.test["event_ts"].min()
