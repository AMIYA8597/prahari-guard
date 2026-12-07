"""Unit tests for Milestone 5: payer LightGBM baseline ladder, monotonic constraints, SHAP, ONNX."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from ai.features.payer.builder import extract_payer_feature_matrix
from ai.features.versioning import PAYER_MODEL_NUMERIC_FEATURES
from ai.models.payer.predict import predict_payer_assessment
from ai.models.payer.train import run_payer_training_pipeline


def test_payer_training_ladder_shap_and_onnx_parity(tmp_path: Path) -> None:
    res = run_payer_training_pipeline(
        dataset_seed=42,
        num_accounts=180,
        num_days=16,
        model_version="payer-lgbm-test-v1",
        log_mlflow=True,
        tracking_uri=(tmp_path / "mlruns").as_uri(),
        artifacts_dir=tmp_path / "artifacts",
    )

    # All baseline ladder stages recorded honestly
    assert {
        "A0_rules_baseline",
        "A1a_logistic_regression",
        "A1b_xgboost_baseline",
        "A2a_lightgbm_default",
        "A2b_lightgbm_tuned_monotonic_uncalibrated",
        "A2c_lightgbm_calibrated",
    }.issubset(res.baseline_ladder.keys())

    # Trained LightGBM significantly beats random/trivial classifier on PR-AUC
    lgbm_m = res.baseline_ladder["A2c_lightgbm_calibrated"]
    assert 0.0 <= lgbm_m["pr_auc"] <= 1.0
    assert lgbm_m["pr_auc"] > 0.50

    # ONNX parity verified
    assert res.onnx_max_abs_diff < 1e-3
    assert res.manifest.onnx_artifact_path is not None
    assert Path(res.manifest.onnx_artifact_path).exists()
    assert Path(res.manifest.artifact_path).exists()

    # Predict with SHAP top-3 finite reasons
    x_sample = np.zeros((1, len(PAYER_MODEL_NUMERIC_FEATURES)), dtype=np.float32)
    idx_amt = PAYER_MODEL_NUMERIC_FEATURES.index("amount_paise")
    idx_call = PAYER_MODEL_NUMERIC_FEATURES.index("session_on_active_call")
    x_sample[0, idx_amt] = 5_000_000.0
    x_sample[0, idx_call] = 1.0

    assessment = predict_payer_assessment(
        model=res.model,
        calibrator=res.calibrator,
        explainer=res.explainer,
        x_row=x_sample,
        model_version=res.manifest.model_version,
        feature_schema_version=res.manifest.feature_schema_version,
        prediction_timestamp=datetime(2026, 11, 20, 10, 0, tzinfo=UTC),
    )
    assert 0.0 <= assessment.calibrated_score <= 1.0
    assert len(assessment.explanation.top_reasons) <= 3
    assert len(assessment.explanation.top_reasons) >= 1
    assert assessment.requires_policy_evaluation is True

    # Global SHAP importance includes finite values for every feature
    imp = res.test_evaluation["global_shap_importance"]
    assert len(imp) == len(PAYER_MODEL_NUMERIC_FEATURES)
    assert all(np.isfinite(v) for v in imp.values())

    # Check reproducibility of extract_payer_feature_matrix shape
    mat = extract_payer_feature_matrix(pd.DataFrame([dict.fromkeys(PAYER_MODEL_NUMERIC_FEATURES, 0)]))
    assert mat.shape == (1, len(PAYER_MODEL_NUMERIC_FEATURES))
