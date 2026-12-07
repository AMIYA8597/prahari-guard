"""Unit tests for Milestone 1: environment, deterministic seeds, schemas, config, and MLflow."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest

from ai.config_loader import ensure_ai_directories, load_ai_config
from ai.reproducibility import log_mlflow_experiment, set_global_seed, sha256_bytes, sha256_file
from ai.schemas.feature_schema import FEATURE_SCHEMA_VERSION, FeatureSchemaFs1
from ai.schemas.prediction_schema import (
    CombinedAssessmentSummary,
    CombinedRiskAssessment,
    ComponentAssessmentSummary,
    PayerRiskAssessment,
)


def test_seed_reproducibility() -> None:
    set_global_seed(42)
    a1 = np.random.rand(5)
    set_global_seed(42)
    a2 = np.random.rand(5)
    assert np.allclose(a1, a2)

    import torch

    set_global_seed(42)
    t1 = torch.rand(4)
    set_global_seed(42)
    t2 = torch.rand(4)
    assert torch.allclose(t1, t2)


def test_configs_and_directories(tmp_path: Path) -> None:
    dirs = ensure_ai_directories()
    assert dirs["models"].exists()
    assert dirs["data_manifests"].exists()

    for cfg_name in (
        "datasets",
        "payer_model",
        "mule_model",
        "graph_model",
        "calibration",
        "risk_fusion",
        "drift",
    ):
        cfg = load_ai_config(cfg_name)
        assert isinstance(cfg, dict)
        assert cfg

    f = tmp_path / "sample.bin"
    f.write_bytes(b"prahari-checksum-test")
    assert sha256_file(f) == sha256_bytes(b"prahari-checksum-test")


def test_schemas_and_part1_import() -> None:
    assert FEATURE_SCHEMA_VERSION == "fs-1"
    fs1 = FeatureSchemaFs1(first_time_payee=True, out_count_1h=2)
    assert fs1.to_dict()["out_count_1h"] == 2

    now = datetime(2026, 12, 5, 5, 0, tzinfo=UTC)
    payer = PayerRiskAssessment(
        model_version="payer-lgbm-v1",
        feature_schema_version="fs-2",
        raw_score=0.81,
        calibrated_score=0.76,
        risk_band="HIGH",
        prediction_timestamp=now,
    )
    assert payer.requires_policy_evaluation is True

    combined = CombinedRiskAssessment(
        payer_assessment=ComponentAssessmentSummary(
            score=0.76,
            status="AVAILABLE",
            model_version="payer-lgbm-v1",
        ),
        beneficiary_assessment=ComponentAssessmentSummary(
            score=None,
            status="UNAVAILABLE",
            model_version=None,
        ),
        combined_assessment=CombinedAssessmentSummary(
            score=0.76,
            risk_band="HIGH",
            reason_codes=["PAYER_HIGH"],
        ),
        contributing_signals=["payer"],
        missing_signals=["beneficiary"],
        confidence_status="DEGRADED",
    )
    assert combined.policy_evaluation_required is True


def test_local_mlflow_logging(tmp_path: Path) -> None:
    tracking_uri = (tmp_path / "mlruns").as_uri()
    artifact = tmp_path / "note.txt"
    artifact.write_text("reproducible-run", encoding="utf-8")

    run_id = log_mlflow_experiment(
        experiment_name="prahari-m1-smoke",
        run_name="m1-seed-check",
        params={"seed": 42, "schema": FEATURE_SCHEMA_VERSION},
        metrics={"pr_auc_smoke": 0.85},
        tags={"milestone": "M1"},
        artifact_paths=[artifact],
        tracking_uri=tracking_uri,
    )
    assert run_id
    assert (tmp_path / "mlruns").exists()


def test_mlflow_is_lazy_and_optional_for_runtime_inference(monkeypatch: pytest.MonkeyPatch) -> None:
    import builtins
    import sys

    import ai.reproducibility as repro

    assert hasattr(repro, "sha256_file")

    real_import = builtins.__import__

    def _block_mlflow(name: str, *args: object, **kwargs: object) -> object:
        if name == "mlflow" or name.startswith("mlflow."):
            raise ImportError("simulated missing mlflow")
        return real_import(name, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.delitem(sys.modules, "mlflow", raising=False)
    monkeypatch.setattr(builtins, "__import__", _block_mlflow)

    with pytest.raises(RuntimeError, match="prahari-ai\\[tracking\\]"):
        repro.configure_mlflow("missing-test")
