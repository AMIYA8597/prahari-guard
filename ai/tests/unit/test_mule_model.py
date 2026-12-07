"""Unit tests for Milestone 6: tabular mule XGBoost baseline ladder & entity-disjoint splits."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from ai.features.versioning import MULE_MODEL_TABULAR_FEATURES
from ai.models.mule.predict import predict_mule_account_assessment, score_mule_batch
from ai.models.mule.train import run_mule_tabular_training_pipeline


def test_mule_tabular_training_ladder_and_entity_disjoint_splits(tmp_path: Path) -> None:
    res = run_mule_tabular_training_pipeline(
        dataset_seed=42,
        num_accounts=220,
        num_days=16,
        model_version="mule-xgb-test-v1",
        log_mlflow=True,
        tracking_uri=(tmp_path / "mlruns").as_uri(),
        artifacts_dir=tmp_path / "artifacts",
    )

    assert {
        "A0_mule_rules_baseline",
        "A1_mule_logistic_regression",
        "A3_mule_xgboost_tabular",
    }.issubset(res.baseline_ladder.keys())

    # Verify strict entity-disjointness across train/val/cal/test accounts
    splits = res.split_frames
    s_tr = set(splits["train"]["account_ref"])
    s_va = set(splits["val"]["account_ref"])
    s_ca = set(splits["cal"]["account_ref"])
    s_te = set(splits["test"]["account_ref"])
    assert s_tr.isdisjoint(s_va)
    assert s_tr.isdisjoint(s_ca)
    assert s_tr.isdisjoint(s_te)
    assert s_va.isdisjoint(s_te)
    assert s_ca.isdisjoint(s_te)

    assert res.baseline_ladder["A3_mule_xgboost_tabular"]["pr_auc"] > 0.40
    assert Path(res.manifest.artifact_path).exists()

    # Batch scoring contract
    x_row = np.zeros((1, len(MULE_MODEL_TABULAR_FEATURES)), dtype=np.float32)
    single = predict_mule_account_assessment(
        account_ref="PRBA_ACCT_000001",
        model=res.model,
        calibrator=res.calibrator,
        x_row=x_row,
        model_version=res.manifest.model_version,
        computed_at=datetime(2026, 11, 20, 10, 0, tzinfo=UTC),
        top_reasons=["PAYEE_FAN_IN_HIGH"],
    )
    assert single.status == "AVAILABLE"
    assert single.score is not None
    assert 0.0 <= single.score <= 1.0

    batch = score_mule_batch(
        accounts_refs=["PRBA_ACCT_000001", "PRBA_ACCT_000002"],
        model=res.model,
        calibrator=res.calibrator,
        x_mat=np.vstack([x_row, x_row]),
        model_version=res.manifest.model_version,
        computed_at=datetime(2026, 11, 20, 10, 0, tzinfo=UTC),
    )
    assert len(batch) == 2
