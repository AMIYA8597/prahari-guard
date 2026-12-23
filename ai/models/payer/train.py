"""Payer APP scam baseline ladder training, tuning, calibration, ONNX export, and manifest generation."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from ai.calibration.calibrator import ProbabilityCalibrator, fit_and_compare_calibrators
from ai.config_loader import ensure_ai_directories, load_ai_config
from ai.evaluation.leakage_checks import check_payer_training_integrity
from ai.evaluation.metrics import compute_classification_metrics
from ai.evaluation.temporal_evaluation import temporal_train_val_cal_test_split
from ai.evaluation.threshold_analysis import select_threshold_profiles
from ai.explainability.payer_shap import PayerShapExplainer
from ai.features.payer.builder import build_offline_payer_feature_dataset, extract_payer_feature_matrix
from ai.features.versioning import PAYER_FEATURE_SCHEMA_VERSION, PAYER_MODEL_NUMERIC_FEATURES
from ai.models.baselines.logistic_regression import LogisticRegressionBaseline
from ai.models.baselines.rules_baseline import PayerRulesBaseline
from ai.models.baselines.xgboost_baseline import XGBoostTabularBaseline
from ai.models.payer.evaluate import evaluate_payer_test_split
from ai.models.payer.model import PayerLightGBMModel
from ai.reproducibility import (
    AI_ROOT,
    get_git_commit_sha,
    log_mlflow_experiment,
    portable_artifact_ref,
    set_global_seed,
)
from ai.schemas.model_schema import ModelManifest
from ai.simulation.scamworld.generator import ScamWorldConfig, generate_scamworld_dataset


@dataclass(slots=True)
class PayerTrainingResult:
    model: PayerLightGBMModel
    calibrator: ProbabilityCalibrator
    explainer: PayerShapExplainer
    manifest: ModelManifest
    baseline_ladder: dict[str, dict[str, Any]]
    test_evaluation: dict[str, Any]
    onnx_max_abs_diff: float


def run_payer_training_pipeline(
    *,
    dataset_seed: int = 42,
    num_accounts: int = 600,
    num_days: int = 28,
    model_version: str = "payer-lgbm-v1",
    log_mlflow: bool = True,
    tracking_uri: str | None = None,
    artifacts_dir: str | Path | None = None,
    txns_df: pd.DataFrame | None = None,
    accounts_df: pd.DataFrame | None = None,
) -> PayerTrainingResult:
    """Train & benchmark full payer baseline ladder + tuned calibrated LightGBM + SHAP + ONNX."""
    cfg = load_ai_config("payer_model")
    seed = int(cfg.get("random_seed", dataset_seed))
    set_global_seed(seed)
    dirs = ensure_ai_directories()
    art_root = Path(artifacts_dir) if artifacts_dir else AI_ROOT / "artifacts"

    if txns_df is None or accounts_df is None:
        ds = generate_scamworld_dataset(
            ScamWorldConfig(
                seed=dataset_seed,
                version=f"scamworld-payer-s{dataset_seed}",
                num_accounts=num_accounts,
                num_days=num_days,
                n_digital_arrest=45,
                n_investment_scam=45,
            )
        )
        txns = ds.transactions_df
        accts = ds.accounts_df
        ds_ver = ds.config.version
    else:
        txns = txns_df
        accts = accounts_df
        ds_ver = f"custom-s{dataset_seed}"

    # Serving parity: train on exactly the features the live fs-1 path can compute (P3 item 23).
    builder_kwargs = {"include_payee_risk_snapshot": True, "serving_parity": True}
    feat_df = build_offline_payer_feature_dataset(txns, accts, **builder_kwargs)
    splits = temporal_train_val_cal_test_split(feat_df)

    x_train = extract_payer_feature_matrix(splits.train)
    y_train = splits.train["y_app_scam"].to_numpy(dtype=int)
    x_val = extract_payer_feature_matrix(splits.val)
    y_val = splits.val["y_app_scam"].to_numpy(dtype=int)
    x_cal = extract_payer_feature_matrix(splits.cal)
    y_cal = splits.cal["y_app_scam"].to_numpy(dtype=int)
    x_test = extract_payer_feature_matrix(splits.test)
    y_test = splits.test["y_app_scam"].to_numpy(dtype=int)

    n_neg = int(np.sum(y_train == 0))
    n_pos = max(1, int(np.sum(y_train == 1)))
    spw = float(n_neg) / float(n_pos)

    hn_test = splits.test["is_hard_negative"].to_numpy(dtype=bool)
    amt_test = splits.test["amount_paise"].to_numpy(dtype=np.int64)

    ladder: dict[str, dict[str, Any]] = {}

    # Stage 1: Deterministic Part 1 YAML rules baseline
    rules = PayerRulesBaseline()
    rules_test_scores = rules.predict_proba(splits.test)
    ladder["A0_rules_baseline"] = compute_classification_metrics(
        y_test, rules_test_scores, threshold=0.5, amounts_paise=amt_test, is_hard_negative=hn_test
    )

    # Stage 2: Logistic Regression baseline
    lr = LogisticRegressionBaseline(random_state=seed).fit(x_train, y_train)
    lr_test_scores = lr.predict_proba(x_test)
    ladder["A1a_logistic_regression"] = compute_classification_metrics(
        y_test, lr_test_scores, threshold=0.5, amounts_paise=amt_test, is_hard_negative=hn_test
    )

    # Stage 3: XGBoost tabular baseline
    xgb = XGBoostTabularBaseline(random_state=seed, scale_pos_weight=spw).fit(
        x_train, y_train, x_val=x_val, y_val=y_val
    )
    xgb_test_scores = xgb.predict_proba(x_test)
    ladder["A1b_xgboost_baseline"] = compute_classification_metrics(
        y_test, xgb_test_scores, threshold=0.5, amounts_paise=amt_test, is_hard_negative=hn_test
    )

    # Stage 4: LightGBM default (unconstrained)
    lgbm_default = PayerLightGBMModel(
        params={**cfg["lightgbm"], "scale_pos_weight": spw, "num_leaves": 31, "learning_rate": 0.05},
        monotone_increasing=(),
        random_state=seed,
    ).fit(x_train, y_train, x_val=x_val, y_val=y_val)
    lgbm_def_test = lgbm_default.predict_proba(x_test)
    ladder["A2a_lightgbm_default"] = compute_classification_metrics(
        y_test, lgbm_def_test, threshold=0.5, amounts_paise=amt_test, is_hard_negative=hn_test
    )

    # Stage 5: Controlled hyperparameter & monotonic-constraint selection on VALIDATION PR-AUC
    mono_cfg = cfg.get("monotonic_constraints", {})
    mono_feats = tuple(mono_cfg.get("increasing_features", ())) if mono_cfg.get("enabled", True) else ()
    candidates = [
        {"num_leaves": 15, "max_depth": 4, "learning_rate": 0.04, "min_child_samples": 20},
        {"num_leaves": 31, "max_depth": 6, "learning_rate": 0.05, "min_child_samples": 25},
        {"num_leaves": 23, "max_depth": 5, "learning_rate": 0.03, "min_child_samples": 15},
    ]
    best_model = lgbm_default
    best_val_pr = -1.0
    best_cand_params: dict[str, Any] = {}
    for cand in candidates:
        m = PayerLightGBMModel(
            params={**cfg["lightgbm"], **cand, "scale_pos_weight": spw},
            monotone_increasing=mono_feats,
            random_state=seed,
        ).fit(x_train, y_train, x_val=x_val, y_val=y_val)
        val_metrics = compute_classification_metrics(y_val, m.predict_proba(x_val))
        if val_metrics["pr_auc"] > best_val_pr:
            best_val_pr = val_metrics["pr_auc"]
            best_model = m
            best_cand_params = cand

    raw_test_scores = best_model.predict_proba(x_test)
    ladder["A2b_lightgbm_tuned_monotonic_uncalibrated"] = compute_classification_metrics(
        y_test, raw_test_scores, threshold=0.5, amounts_paise=amt_test, is_hard_negative=hn_test
    )

    # Stage 6: Probability Calibration on dedicated `cal` split (never test!)
    # Selection is out-of-fold on `cal`; reported Brier/ECE are on `val`, which the calibrator never saw.
    cal_path = art_root / "calibrators" / f"{model_version}_calibrator.json"
    raw_val_scores = best_model.predict_proba(x_val)
    calibrator, cal_meta, cal_comparison = fit_and_compare_calibrators(
        raw_cal=best_model.predict_proba(x_cal),
        y_cal=y_cal,
        model_version=model_version,
        dataset_version=ds_ver,
        calibrator_version=f"{model_version}-cal-1",
        save_path=cal_path,
        raw_holdout=raw_val_scores,
        y_holdout=y_val,
        holdout_name="val",
        seed=seed,
    )
    cal_test_scores = calibrator.predict_proba(raw_test_scores)
    cal_val_scores = calibrator.predict_proba(raw_val_scores)

    # Threshold selection strictly on validation split
    thresholds = select_threshold_profiles(y_val, cal_val_scores, alert_budget_frac=0.02, max_fp_per_1k=5.0)
    op_threshold = thresholds[0].threshold

    test_eval = evaluate_payer_test_split(
        test_df=splits.test,
        y_test=y_test,
        scores=cal_test_scores,
        threshold=op_threshold,
    )
    ladder["A2c_lightgbm_calibrated"] = test_eval["metrics"]

    # Stage 7: SHAP Explainer & ONNX Export
    explainer = PayerShapExplainer(best_model.clf.booster_, PAYER_MODEL_NUMERIC_FEATURES)
    test_eval["global_shap_importance"] = explainer.global_importance(x_test[: min(200, len(x_test))])

    model_path = art_root / "models" / f"{model_version}.lgbm.json"
    _, model_sha = best_model.save(model_path)

    onnx_path = art_root / "models" / f"{model_version}.onnx"
    _, onnx_sha, onnx_diff = best_model.export_onnx(
        onnx_path,
        verify_batch=x_test[: min(64, len(x_test))],
    )

    leakage_report = check_payer_training_integrity(
        split_frames={"train": splits.train, "val": splits.val, "cal": splits.cal, "test": splits.test},
        feature_columns=PAYER_MODEL_NUMERIC_FEATURES,
        txns_df=txns,
        accounts_df=accts,
        full_feature_df=feat_df,
        builder_kwargs=builder_kwargs,
    )

    manifest = ModelManifest(
        model_name="payer_app_risk",
        model_version=model_version,
        model_type="LIGHTGBM",
        kind="PAYER_APP",
        dataset_version=ds_ver,
        feature_schema_version=PAYER_FEATURE_SCHEMA_VERSION,
        training_code_commit=get_git_commit_sha(),
        training_config={
            **cfg["lightgbm"],
            **best_cand_params,
            "scale_pos_weight": round(spw, 4),
            "monotonic_features": list(mono_feats),
            "cal_comparison": cal_comparison,
        },
        random_seed=seed,
        training_timestamp=datetime.now(UTC),
        train_period=splits.train_period,
        val_period=splits.val_period,
        test_period=splits.test_period,
        metrics={k: float(v) for k, v in test_eval["metrics"].items() if isinstance(v, int | float)},
        calibration=cal_meta,
        thresholds=thresholds,
        artifact_path=portable_artifact_ref(model_path),
        artifact_sha256=model_sha,
        onnx_artifact_path=portable_artifact_ref(onnx_path),
        onnx_artifact_sha256=onnx_sha,
        inference_requirements={
            "onnx_max_abs_diff": onnx_diff,
            "n_features": len(PAYER_MODEL_NUMERIC_FEATURES),
        },
        leakage_checks_passed=bool(leakage_report["passed"]),
        leakage_report=leakage_report,
        model_card_path="docs/MODEL_CARD.md",
        approval_state="CALIBRATED",
    )
    manifest_path = art_root / "manifests" / f"{model_version}.manifest.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(manifest.model_dump_json(indent=2), encoding="utf-8")

    if log_mlflow:
        log_mlflow_experiment(
            experiment_name=str(cfg.get("mlflow_experiment", "prahari-payer-app")),
            run_name=f"{model_version}-seed{seed}",
            params={
                "model_version": model_version,
                "dataset_version": ds_ver,
                "feature_schema_version": PAYER_FEATURE_SCHEMA_VERSION,
                "seed": seed,
                "scale_pos_weight": round(spw, 3),
                **best_cand_params,
            },
            metrics=manifest.metrics,
            tags={"milestone": "M5", "kind": "PAYER_APP"},
            artifact_paths=[manifest_path],
            tracking_uri=tracking_uri,
        )

    _ = dirs  # ensure directories initialized
    return PayerTrainingResult(
        model=best_model,
        calibrator=calibrator,
        explainer=explainer,
        manifest=manifest,
        baseline_ladder=ladder,
        test_evaluation=test_eval,
        onnx_max_abs_diff=onnx_diff,
    )
