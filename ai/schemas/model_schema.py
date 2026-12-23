"""Model lifecycle, manifest, calibration, and governance schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ModelApprovalState = Literal[
    "EXPERIMENT",
    "TRAINED",
    "VALIDATED",
    "CALIBRATED",
    "STAGING",
    "APPROVED",
    "DEPLOYED",
    "RETIRED",
]


class CalibrationMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    calibrator_version: str
    method: Literal["isotonic", "sigmoid", "none"]
    calibration_dataset: str
    calibration_timestamp: datetime
    brier_score: float
    ece: float
    # Where brier_score/ece were measured. Never the rows the calibrator was fitted on:
    # "holdout:<split>" when a held-out split is supplied, else "calibration_out_of_fold".
    evaluation_split: str | None = None
    calibrator_artifact_path: str | None = None
    calibrator_sha256: str | None = None


class ThresholdProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    profile_name: str
    threshold: float = Field(ge=0.0, le=1.0)
    rationale: str
    alert_budget: float | None = None
    expected_fp_per_1k: float | None = None


class ModelManifest(BaseModel):
    """Immutable manifest accompanying every trained or exported model artifact."""

    model_config = ConfigDict(extra="forbid")

    model_name: str
    model_version: str
    model_type: Literal[
        "RULES_BASELINE",
        "LOGISTIC_REGRESSION",
        "LIGHTGBM",
        "XGBOOST",
        "GRAPHSAGE",
        "GAT",
        "HYBRID_MULE_XGB",
        "RISK_FUSION",
    ]
    kind: Literal["PAYER_APP", "PAYEE_MULE", "GRAPH_ENCODER", "RISK_FUSION"]
    dataset_version: str
    feature_schema_version: str
    training_code_commit: str
    training_config: dict[str, Any]
    random_seed: int
    training_timestamp: datetime
    train_period: str | None = None
    val_period: str | None = None
    test_period: str | None = None
    metrics: dict[str, float]
    calibration: CalibrationMetadata | None = None
    thresholds: list[ThresholdProfile] = Field(default_factory=list)
    artifact_path: str
    artifact_sha256: str
    onnx_artifact_path: str | None = None
    onnx_artifact_sha256: str | None = None
    inference_requirements: dict[str, Any] = Field(default_factory=dict)
    leakage_checks_passed: bool = False
    # The individual checks behind leakage_checks_passed (name -> {"passed": bool, "detail": str}).
    leakage_report: dict[str, Any] | None = None
    model_card_path: str | None = None
    # Who trained/registered the model; the registry refuses approval by the same identity.
    trained_by: str | None = None
    approval_state: ModelApprovalState = "TRAINED"
    approved_by: str | None = None
    approved_at: datetime | None = None
    rollback_from_version: str | None = None
