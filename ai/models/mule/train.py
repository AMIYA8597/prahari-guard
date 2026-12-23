"""Tabular mule account training pipeline with entity-disjoint temporal evaluation."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from ai.calibration.calibrator import ProbabilityCalibrator, fit_and_compare_calibrators
from ai.config_loader import ensure_ai_directories, load_ai_config
from ai.evaluation.leakage_checks import check_mule_training_integrity
from ai.evaluation.metrics import compute_classification_metrics
from ai.evaluation.threshold_analysis import select_threshold_profiles
from ai.features.mule.builder import build_mule_feature_dataset
from ai.features.versioning import MULE_FEATURE_SCHEMA_VERSION, MULE_MODEL_TABULAR_FEATURES
from ai.models.baselines.logistic_regression import LogisticRegressionBaseline
from ai.models.baselines.rules_baseline import MuleRulesBaseline
from ai.models.mule.evaluate import evaluate_mule_test_split
from ai.models.mule.model import MuleXGBoostModel, extract_mule_feature_matrix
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
class MuleTabularTrainingResult:
    model: MuleXGBoostModel
    calibrator: ProbabilityCalibrator
    manifest: ModelManifest
    baseline_ladder: dict[str, dict[str, Any]]
    test_evaluation: dict[str, Any]
    split_frames: dict[str, pd.DataFrame]


def mule_split_cutoffs(start_ts: datetime, num_days: int) -> dict[str, datetime]:
    """Point-in-time cutoff per split; strictly increasing train < val < cal < test."""
    return {
        "train": start_ts + timedelta(days=max(6, int(num_days * 0.65))),
        "val": start_ts + timedelta(days=max(8, int(num_days * 0.80))),
        "cal": start_ts + timedelta(days=max(9, int(num_days * 0.90))),
        "test": start_ts + timedelta(days=num_days),
    }


def build_entity_disjoint_temporal_mule_splits(
    *,
    txns_df: pd.DataFrame,
    accounts_df: pd.DataFrame,
    rels_df: pd.DataFrame,
    start_ts: datetime,
    num_days: int,
    seed: int = 42,
) -> dict[str, pd.DataFrame]:
    """Create entity-disjoint account splits evaluated at chronological cutoffs.

    Train accounts are evaluated at t_train, Val at t_val, Cal at t_cal, Test at t_test,
    guaranteeing zero account overlap and strict temporal ordering.
    """
    rng = np.random.default_rng(seed)
    accts = accounts_df.copy().reset_index(drop=True)
    # Stratified shuffle by mule status so each split preserves base rate
    mule_idx = accts.index[accts["is_mule_account"].astype(bool)].to_numpy()
    legit_idx = accts.index[~accts["is_mule_account"].astype(bool)].to_numpy()
    rng.shuffle(mule_idx)
    rng.shuffle(legit_idx)

    def _slice(arr: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        n = len(arr)
        i1 = int(n * 0.55)
        i2 = int(n * 0.70)
        i3 = int(n * 0.82)
        return arr[:i1], arr[i1:i2], arr[i2:i3], arr[i3:]

    m_tr, m_va, m_ca, m_te = _slice(mule_idx)
    l_tr, l_va, l_ca, l_te = _slice(legit_idx)

    split_indices = {
        "train": np.concatenate([m_tr, l_tr]),
        "val": np.concatenate([m_va, l_va]),
        "cal": np.concatenate([m_ca, l_ca]),
        "test": np.concatenate([m_te, l_te]),
    }
    cutoffs = mule_split_cutoffs(start_ts, num_days)

    frames: dict[str, pd.DataFrame] = {}
    for split_name, idxs in split_indices.items():
        sub_accts = accts.iloc[idxs].copy()
        frames[split_name] = build_mule_feature_dataset(
            txns_df=txns_df,
            accounts_df=sub_accts,
            rels_df=rels_df,
            cutoff_ts=cutoffs[split_name],
        )
    return frames


def run_mule_tabular_training_pipeline(
    *,
    dataset_seed: int = 42,
    num_accounts: int = 600,
    num_days: int = 28,
    model_version: str = "mule-xgb-tabular-v1",
    log_mlflow: bool = True,
    tracking_uri: str | None = None,
    artifacts_dir: str | Path | None = None,
) -> MuleTabularTrainingResult:
    """Train & benchmark A0 rules, A1 Logistic Regression, and A3 Tabular XGBoost mule models."""
    cfg = load_ai_config("mule_model")
    seed = int(cfg.get("random_seed", dataset_seed))
    set_global_seed(seed)
    ensure_ai_directories()
    art_root = Path(artifacts_dir) if artifacts_dir else AI_ROOT / "artifacts"

    ds = generate_scamworld_dataset(
        ScamWorldConfig(
            seed=dataset_seed,
            version=f"scamworld-mule-s{dataset_seed}",
            num_accounts=num_accounts,
            num_days=num_days,
        )
    )
    splits = build_entity_disjoint_temporal_mule_splits(
        txns_df=ds.transactions_df,
        accounts_df=ds.accounts_df,
        rels_df=ds.relationships_df,
        start_ts=ds.config.start_ts,
        num_days=num_days,
        seed=seed,
    )

    x_train = extract_mule_feature_matrix(splits["train"], MULE_MODEL_TABULAR_FEATURES)
    y_train = splits["train"]["is_mule_account"].to_numpy(dtype=int)
    x_val = extract_mule_feature_matrix(splits["val"], MULE_MODEL_TABULAR_FEATURES)
    y_val = splits["val"]["is_mule_account"].to_numpy(dtype=int)
    x_cal = extract_mule_feature_matrix(splits["cal"], MULE_MODEL_TABULAR_FEATURES)
    y_cal = splits["cal"]["is_mule_account"].to_numpy(dtype=int)
    x_test = extract_mule_feature_matrix(splits["test"], MULE_MODEL_TABULAR_FEATURES)
    y_test = splits["test"]["is_mule_account"].to_numpy(dtype=int)

    spw = float(np.sum(y_train == 0)) / float(max(1, int(np.sum(y_train == 1))))
    hn_test = splits["test"]["is_hard_negative"].to_numpy(dtype=bool)

    ladder: dict[str, dict[str, Any]] = {}

    rules = MuleRulesBaseline()
    ladder["A0_mule_rules_baseline"] = compute_classification_metrics(
        y_test, rules.predict_proba(splits["test"]), threshold=0.5, is_hard_negative=hn_test
    )

    lr = LogisticRegressionBaseline(random_state=seed).fit(x_train, y_train)
    ladder["A1_mule_logistic_regression"] = compute_classification_metrics(
        y_test, lr.predict_proba(x_test), threshold=0.5, is_hard_negative=hn_test
    )

    candidates = [
        {"max_depth": 4, "learning_rate": 0.04, "min_child_weight": 3},
        {"max_depth": 5, "learning_rate": 0.05, "min_child_weight": 5},
    ]
    best_model: MuleXGBoostModel | None = None
    best_val_pr = -1.0
    best_cand: dict[str, Any] = {}
    for cand in candidates:
        m = MuleXGBoostModel(
            feature_names=MULE_MODEL_TABULAR_FEATURES,
            params={**cfg["xgboost"], **cand, "scale_pos_weight": spw},
            random_state=seed,
        ).fit(x_train, y_train, x_val=x_val, y_val=y_val)
        vm = compute_classification_metrics(y_val, m.predict_proba(x_val))
        if vm["pr_auc"] > best_val_pr:
            best_val_pr = vm["pr_auc"]
            best_model = m
            best_cand = cand
    if best_model is None:
        msg = "No candidate XGBoost model trained"
        raise RuntimeError(msg)

    # Selection is out-of-fold on `cal`; reported Brier/ECE are on `val`, which the calibrator never saw.
    cal_path = art_root / "calibrators" / f"{model_version}_calibrator.json"
    raw_val = best_model.predict_proba(x_val)
    calibrator, cal_meta, cal_cmp = fit_and_compare_calibrators(
        raw_cal=best_model.predict_proba(x_cal),
        y_cal=y_cal,
        model_version=model_version,
        dataset_version=ds.config.version,
        calibrator_version=f"{model_version}-cal-1",
        save_path=cal_path,
        raw_holdout=raw_val,
        y_holdout=y_val,
        holdout_name="val",
        seed=seed,
    )
    cal_val = calibrator.predict_proba(raw_val)
    cal_test = calibrator.predict_proba(best_model.predict_proba(x_test))

    thresholds = select_threshold_profiles(y_val, cal_val, alert_budget_frac=0.05, max_fp_per_1k=10.0)
    op_thresh = thresholds[0].threshold
    test_eval = evaluate_mule_test_split(
        test_df=splits["test"],
        y_test=y_test,
        scores=cal_test,
        threshold=op_thresh,
    )
    ladder["A3_mule_xgboost_tabular"] = test_eval["metrics"]

    model_path = art_root / "models" / f"{model_version}.xgb.json"
    _, model_sha = best_model.save(model_path)

    leakage_report = check_mule_training_integrity(
        split_frames=splits,
        cutoffs=mule_split_cutoffs(ds.config.start_ts, num_days),
        feature_columns=MULE_MODEL_TABULAR_FEATURES,
        txns_df=ds.transactions_df,
        accounts_df=ds.accounts_df,
        rels_df=ds.relationships_df,
    )

    manifest = ModelManifest(
        model_name="payee_mule_risk",
        model_version=model_version,
        model_type="XGBOOST",
        kind="PAYEE_MULE",
        dataset_version=ds.config.version,
        feature_schema_version=MULE_FEATURE_SCHEMA_VERSION,
        training_code_commit=get_git_commit_sha(),
        training_config={**cfg["xgboost"], **best_cand, "scale_pos_weight": round(spw, 4), "cal": cal_cmp},
        random_seed=seed,
        training_timestamp=datetime.now(UTC),
        metrics={k: float(v) for k, v in test_eval["metrics"].items() if isinstance(v, int | float)},
        calibration=cal_meta,
        thresholds=thresholds,
        artifact_path=portable_artifact_ref(model_path),
        artifact_sha256=model_sha,
        leakage_checks_passed=bool(leakage_report["passed"]),
        leakage_report=leakage_report,
        model_card_path="docs/MODEL_CARD.md",
        approval_state="CALIBRATED",
    )
    m_path = art_root / "manifests" / f"{model_version}.manifest.json"
    m_path.parent.mkdir(parents=True, exist_ok=True)
    m_path.write_text(manifest.model_dump_json(indent=2), encoding="utf-8")

    if log_mlflow:
        log_mlflow_experiment(
            experiment_name=str(cfg.get("mlflow_experiment", "prahari-mule-detection")),
            run_name=f"{model_version}-seed{seed}",
            params={
                "model_version": model_version,
                "dataset_version": ds.config.version,
                "feature_schema_version": MULE_FEATURE_SCHEMA_VERSION,
                "seed": seed,
                **best_cand,
            },
            metrics=manifest.metrics,
            tags={"milestone": "M6", "kind": "PAYEE_MULE"},
            artifact_paths=[m_path],
            tracking_uri=tracking_uri,
        )

    return MuleTabularTrainingResult(
        model=best_model,
        calibrator=calibrator,
        manifest=manifest,
        baseline_ladder=ladder,
        test_evaluation=test_eval,
        split_frames=splits,
    )
