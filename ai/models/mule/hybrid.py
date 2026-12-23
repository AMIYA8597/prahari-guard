"""Hybrid Mule Model: XGBoost stacking tabular features, graph statistics and out-of-fold GNN scores.

Leakage controls (each one is checked by ``tests/unit/test_training_integrity.py``):

* One graph per split, built at that split's cutoff. The GNNs are trained on the *train-cutoff*
  graph only, so no edge after the train cutoff influences their weights.
* Train rows get *out-of-fold* GNN scores (K-fold over train accounts); val/cal/test rows are
  scored by the full-train GNN on their own cutoff graph. A row's own label never reaches the
  GNN score that the stacker sees for it.
* GNN training runs a fixed number of epochs without reading val labels; variant selection
  (A3..A6) uses validation PR-AUC only and test is scored once, after selection.
* Thresholds are chosen on *calibrated* validation scores, the space they are applied in.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import numpy as np
import pandas as pd
import torch
from sklearn.model_selection import StratifiedKFold

from ai.calibration.calibrator import fit_and_compare_calibrators
from ai.config_loader import ensure_ai_directories, load_ai_config
from ai.evaluation.leakage_checks import check_mule_training_integrity
from ai.evaluation.metrics import compute_classification_metrics
from ai.evaluation.threshold_analysis import select_threshold_profiles
from ai.features.graph.graph_builder import BuiltHeteroGraph, build_heterogeneous_graph
from ai.features.graph.graph_stats import compute_graph_statistics
from ai.features.versioning import (
    MULE_FEATURE_SCHEMA_VERSION,
    MULE_GRAPH_STAT_FEATURES,
    MULE_MODEL_TABULAR_FEATURES,
)
from ai.models.graph.embeddings import extract_account_embeddings
from ai.models.graph.evaluate import evaluate_graph_node_predictions
from ai.models.graph.trainer import GraphTrainingResult, predict_account_probs, train_hetero_gnn
from ai.models.mule.evaluate import evaluate_mule_test_split
from ai.models.mule.model import MuleXGBoostModel, extract_mule_feature_matrix
from ai.models.mule.train import build_entity_disjoint_temporal_mule_splits, mule_split_cutoffs
from ai.reproducibility import (
    AI_ROOT,
    get_git_commit_sha,
    log_mlflow_experiment,
    portable_artifact_ref,
    set_global_seed,
)
from ai.schemas.model_schema import ModelManifest
from ai.simulation.scamworld.generator import ScamWorldConfig, generate_scamworld_dataset

GnnType = Literal["GRAPHSAGE", "GAT"]

SPLITS: tuple[str, ...] = ("train", "val", "cal", "test")
GNN_SCORE_COLUMNS: dict[GnnType, str] = {"GRAPHSAGE": "gnn_sage_score", "GAT": "gnn_gat_score"}
_GNN_DISPLAY_NAMES: dict[str, GnnType] = {"GraphSAGE": "GRAPHSAGE", "GAT": "GAT"}
_MAX_OOF_FOLDS = 5
_MIN_OOF_FOLDS = 2


@dataclass(slots=True)
class HybridMuleBenchmarkResult:
    ablations: dict[str, dict[str, Any]]
    graph_benchmarks: dict[str, dict[str, Any]]
    best_model_name: str
    best_manifest: ModelManifest
    sage_embeddings_manifest: dict[str, Any]
    gat_embeddings_manifest: dict[str, Any]
    split_frames: dict[str, pd.DataFrame]


@dataclass(slots=True)
class _GnnScores:
    by_split: dict[str, pd.Series]  # per split: account_ref -> GNN score
    test_probs: np.ndarray
    train_seconds: float
    peak_rss_mb: float
    embeddings_manifest: dict[str, Any]
    extraction_seconds: float
    oof_folds: int


def _mask(acct_map: dict[str, int], refs: pd.Series) -> torch.Tensor:
    m = torch.zeros(len(acct_map), dtype=torch.bool)
    for r in refs.astype(str):
        m[acct_map[r]] = True
    return m


def _scores_for(probs: np.ndarray, acct_map: dict[str, int], refs: pd.Series) -> pd.Series:
    keys = refs.astype(str).tolist()
    return pd.Series([float(probs[acct_map[r]]) for r in keys], index=keys, dtype=float)


def _gnn_out_of_fold_scores(
    *,
    model_type: GnnType,
    graphs: dict[str, BuiltHeteroGraph],
    splits: dict[str, pd.DataFrame],
    gnn_kwargs: dict[str, Any],
    seed: int,
    save_dir: Path,
) -> _GnnScores:
    """GNN score per account: out-of-fold for train rows, full-train model on later-cutoff graphs."""
    g_train = graphs["train"]
    acct_map = g_train.node_maps["ACCOUNT"]
    empty = torch.zeros(len(acct_map), dtype=torch.bool)
    tr_refs = splits["train"]["account_ref"].astype(str).reset_index(drop=True)
    tr_y = splits["train"]["is_mule_account"].to_numpy(dtype=int)

    def _fit(mask: torch.Tensor, version: str) -> GraphTrainingResult:
        return train_hetero_gnn(
            data=g_train.data,
            train_mask=mask,
            val_mask=empty,
            test_mask=empty,
            model_type=model_type,
            model_version=version,
            seed=seed,
            early_stopping=False,
            **gnn_kwargs,
        )

    n_folds = int(min(_MAX_OOF_FOLDS, np.sum(tr_y == 1), np.sum(tr_y == 0)))
    oof = np.zeros(len(tr_refs), dtype=float)
    if n_folds >= _MIN_OOF_FOLDS:
        folds = StratifiedKFold(n_splits=n_folds, shuffle=True, random_state=seed)
        for k, (fit_idx, held_idx) in enumerate(folds.split(np.zeros(len(tr_y)), tr_y)):
            fold_res = _fit(_mask(acct_map, tr_refs.iloc[fit_idx]), f"{model_type.lower()}-oof{k}")
            probs = predict_account_probs(fold_res.model, g_train.data)
            oof[held_idx] = [probs[acct_map[r]] for r in tr_refs.iloc[held_idx]]
    else:
        n_folds = 0  # too few positives for K-fold: a constant score carries no label information
        oof[:] = float(np.mean(tr_y)) if len(tr_y) else 0.0

    full = _fit(_mask(acct_map, tr_refs), f"{model_type.lower()}-v1")
    by_split = {"train": pd.Series(oof, index=tr_refs.tolist(), dtype=float)}
    for s in SPLITS[1:]:
        g = graphs[s]
        if g.node_maps["ACCOUNT"] != acct_map:
            msg = f"ACCOUNT node order differs between train and {s} graphs"
            raise ValueError(msg)
        by_split[s] = _scores_for(
            predict_account_probs(full.model, g.data), acct_map, splits[s]["account_ref"]
        )

    emb = extract_account_embeddings(
        encoder_model=full.model,
        data=graphs["test"].data,
        account_node_map=acct_map,
        graph_version=graphs["test"].graph_version,
        model_version=f"{model_type.lower()}-v1",
        cutoff_ts=graphs["test"].cutoff_ts,
        save_dir=save_dir,
    )
    return _GnnScores(
        by_split=by_split,
        test_probs=by_split["test"].to_numpy(dtype=float),
        train_seconds=full.train_seconds,
        peak_rss_mb=full.peak_rss_mb,
        embeddings_manifest={**emb.manifest, "trained_on_graph": g_train.graph_version},
        extraction_seconds=emb.extraction_seconds,
        oof_folds=n_folds,
    )


def run_hybrid_mule_pipeline(
    *,
    dataset_seed: int = 42,
    num_accounts: int = 600,
    num_days: int = 28,
    gnn_epochs: int = 35,
    log_mlflow: bool = True,
    tracking_uri: str | None = None,
    artifacts_dir: str | Path | None = None,
) -> HybridMuleBenchmarkResult:
    """Train & benchmark A3 (tabular), A4 (+graph stats), A5 (+GraphSAGE), A6 (+GAT) on identical splits."""
    cfg_m = load_ai_config("mule_model")
    cfg_g = load_ai_config("graph_model")
    seed = int(cfg_m.get("random_seed", dataset_seed))
    set_global_seed(seed)
    ensure_ai_directories()
    art_root = Path(artifacts_dir) if artifacts_dir else AI_ROOT / "artifacts"

    ds = generate_scamworld_dataset(
        ScamWorldConfig(
            seed=dataset_seed,
            version=f"scamworld-hybrid-s{dataset_seed}",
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
    cutoffs = mule_split_cutoffs(ds.config.start_ts, num_days)

    # One graph per split cutoff: edges and node features never extend past the split's cutoff.
    graphs = {
        s: build_heterogeneous_graph(
            txns_df=ds.transactions_df,
            accounts_df=ds.accounts_df,
            rels_df=ds.relationships_df,
            cutoff_ts=cutoffs[s],
            graph_version=f"hetero-graph-s{dataset_seed}-{s}",
            dataset_version=ds.config.version,
            save_dir=art_root / "encoders",
        )
        for s in SPLITS
    }

    gnn_cfg: dict[GnnType, dict[str, Any]] = {
        "GRAPHSAGE": {
            "epochs": gnn_epochs,
            "hidden_channels": int(cfg_g["graphsage"]["hidden_channels"]),
            "out_channels": int(cfg_g["graphsage"]["out_channels"]),
        },
        "GAT": {
            "epochs": gnn_epochs,
            "hidden_channels": int(cfg_g["gat"]["hidden_channels"]),
            "out_channels": int(cfg_g["gat"]["out_channels"]),
            "heads": int(cfg_g["gat"]["heads"]),
        },
    }
    gnn: dict[GnnType, _GnnScores] = {
        mt: _gnn_out_of_fold_scores(
            model_type=mt,
            graphs=graphs,
            splits=splits,
            gnn_kwargs=kw,
            seed=seed,
            save_dir=art_root / "encoders",
        )
        for mt, kw in gnn_cfg.items()
    }

    # Graph stats at each split's cutoff; neighbour status is read from ALL accounts but only
    # where it was observed before that cutoff (graph_stats filters on observed_at <= cutoff).
    enriched: dict[str, pd.DataFrame] = {}
    for sname in SPLITS:
        sframe = splits[sname]
        gstat = compute_graph_statistics(
            txns_df=ds.transactions_df,
            accounts_df=ds.accounts_df[ds.accounts_df["account_ref"].isin(sframe["account_ref"])],
            rels_df=ds.relationships_df,
            cutoff_ts=cutoffs[sname],
            status_accounts_df=ds.accounts_df,
        )
        m = sframe.merge(gstat, on="account_ref", how="left")
        for mt, col in GNN_SCORE_COLUMNS.items():
            m[col] = m["account_ref"].astype(str).map(gnn[mt].by_split[sname]).astype(float)
        enriched[sname] = m

    y = {s: enriched[s]["is_mule_account"].to_numpy(dtype=int) for s in SPLITS}
    spw = float(np.sum(y["train"] == 0)) / float(max(1, int(np.sum(y["train"] == 1))))

    feature_sets: dict[str, tuple[str, ...]] = {
        "A3_mule_xgb_tabular": MULE_MODEL_TABULAR_FEATURES,
        "A4_mule_xgb_plus_graph_stats": MULE_MODEL_TABULAR_FEATURES + MULE_GRAPH_STAT_FEATURES,
        "A5_mule_xgb_plus_graphsage": (
            MULE_MODEL_TABULAR_FEATURES + MULE_GRAPH_STAT_FEATURES + (GNN_SCORE_COLUMNS["GRAPHSAGE"],)
        ),
        "A6_mule_xgb_plus_gat": (
            MULE_MODEL_TABULAR_FEATURES + MULE_GRAPH_STAT_FEATURES + (GNN_SCORE_COLUMNS["GAT"],)
        ),
    }

    # Phase 1 — fit, calibrate and threshold every variant using train/val/cal only.
    trained: dict[str, tuple[MuleXGBoostModel, Any, Any, list[Any], dict[str, float]]] = {}
    for label, cols in feature_sets.items():
        x = {s: extract_mule_feature_matrix(enriched[s], cols) for s in ("train", "val", "cal")}
        m_x = MuleXGBoostModel(
            feature_names=cols,
            params={**cfg_m["xgboost"], "scale_pos_weight": spw},
            random_state=seed,
        ).fit(x["train"], y["train"], x_val=x["val"], y_val=y["val"])
        raw_val = m_x.predict_proba(x["val"])
        cal, cal_meta, _ = fit_and_compare_calibrators(
            raw_cal=m_x.predict_proba(x["cal"]),
            y_cal=y["cal"],
            model_version=label,
            dataset_version=ds.config.version,
            calibrator_version=f"{label}-cal-1",
            save_path=art_root / "calibrators" / f"{label}_calibrator.json",
            raw_holdout=raw_val,
            y_holdout=y["val"],
            holdout_name="val",
            seed=seed,
        )
        cal_val = cal.predict_proba(raw_val)
        thresholds = select_threshold_profiles(y["val"], cal_val, alert_budget_frac=0.05, max_fp_per_1k=10.0)
        val_summary = {
            "val_raw_pr_auc": float(compute_classification_metrics(y["val"], raw_val)["pr_auc"]),
            "val_calibrated_brier": float(compute_classification_metrics(y["val"], cal_val)["brier_score"]),
        }
        trained[label] = (m_x, cal, cal_meta, thresholds, val_summary)

    # Phase 2 — select on validation only (ties: lower calibrated val Brier, then fewer features).
    best_label = max(
        feature_sets,
        key=lambda k: (
            trained[k][4]["val_raw_pr_auc"],
            -trained[k][4]["val_calibrated_brier"],
            -len(feature_sets[k]),
        ),
    )

    # Phase 3 — score test once per variant for the ablation report (selection is already fixed).
    ablations: dict[str, dict[str, Any]] = {}
    hn_test = enriched["test"]["is_hard_negative"].to_numpy(dtype=bool)
    for label, cols in feature_sets.items():
        m_x, cal, _meta, thresholds, val_summary = trained[label]
        raw_test = m_x.predict_proba(extract_mule_feature_matrix(enriched["test"], cols))
        raw_metrics = compute_classification_metrics(
            y["test"], raw_test, threshold=0.5, is_hard_negative=hn_test
        )
        op_t = float(thresholds[0].threshold)
        cal_eval = evaluate_mule_test_split(
            test_df=enriched["test"],
            y_test=y["test"],
            scores=cal.predict_proba(raw_test),
            threshold=op_t,
        )
        cm = cal_eval["metrics"]
        ablations[label] = {
            **val_summary,
            "raw_pr_auc": raw_metrics["pr_auc"],
            "raw_recall_at_5pct": raw_metrics["recall_at_5pct_budget"],
            "calibrated_pr_auc": cm["pr_auc"],
            "brier_score": cm["brier_score"],
            "ece": cm.get("ece", float("nan")),
            "operating_threshold": op_t,
            "precision_at_threshold": cm.get("precision", float("nan")),
            "recall_at_threshold": cm.get("recall", float("nan")),
            "hard_negative_fpr": cm.get("hard_negative_fpr", 0.0),
            "n_features": len(cols),
        }

    graph_benchmarks = {
        name: {
            **evaluate_graph_node_predictions(
                y_true=y["test"],
                probs=gnn[mt].test_probs,
                train_seconds=gnn[mt].train_seconds,
                extraction_seconds=gnn[mt].extraction_seconds,
                peak_rss_mb=gnn[mt].peak_rss_mb,
            ),
            "oof_folds": gnn[mt].oof_folds,
            "trained_on_cutoff": cutoffs["train"].isoformat(),
        }
        for name, mt in _GNN_DISPLAY_NAMES.items()
    }

    leakage_report = check_mule_training_integrity(
        split_frames=enriched,
        cutoffs=cutoffs,
        feature_columns=feature_sets[best_label],
        txns_df=ds.transactions_df,
        accounts_df=ds.accounts_df,
        rels_df=ds.relationships_df,
        graph_max_edge_ts={s: graphs[s].max_edge_ts for s in SPLITS},
        gnn_oof_folds={mt: gnn[mt].oof_folds for mt in gnn},
    )

    best_model, _best_cal, best_cal_meta, best_thresholds, _ = trained[best_label]
    model_path = art_root / "models" / "mule-hybrid-v1.xgb.json"
    _, model_sha = best_model.save(model_path)

    best_manifest = ModelManifest(
        model_name="payee_mule_risk",
        model_version="mule-hybrid-v1",
        model_type="HYBRID_MULE_XGB",
        kind="PAYEE_MULE",
        dataset_version=ds.config.version,
        feature_schema_version=MULE_FEATURE_SCHEMA_VERSION,
        training_code_commit=get_git_commit_sha(),
        training_config={
            "selected_ablation": best_label,
            "selection_split": "val",
            "ablations": ablations,
            "graph_benchmarks": graph_benchmarks,
            "split_cutoffs": {s: c.isoformat() for s, c in cutoffs.items()},
        },
        random_seed=seed,
        training_timestamp=datetime.now(UTC),
        metrics={k: float(v) for k, v in ablations[best_label].items() if isinstance(v, int | float)},
        calibration=best_cal_meta,
        thresholds=best_thresholds,
        artifact_path=portable_artifact_ref(model_path),
        artifact_sha256=model_sha,
        leakage_checks_passed=bool(leakage_report["passed"]),
        leakage_report=leakage_report,
        model_card_path="docs/MODEL_CARD.md",
        approval_state="CALIBRATED",
    )
    m_path = art_root / "manifests" / "mule-hybrid-v1.manifest.json"
    m_path.parent.mkdir(parents=True, exist_ok=True)
    m_path.write_text(best_manifest.model_dump_json(indent=2), encoding="utf-8")

    if log_mlflow:
        log_mlflow_experiment(
            experiment_name=str(cfg_m.get("mlflow_experiment", "prahari-mule-detection")),
            run_name=f"mule-hybrid-ablation-seed{seed}",
            params={
                "best_ablation": best_label,
                "seed": seed,
                "graph_version": graphs["train"].graph_version,
            },
            metrics=best_manifest.metrics,
            tags={"milestone": "M9", "kind": "PAYEE_MULE"},
            artifact_paths=[m_path],
            tracking_uri=tracking_uri,
        )

    return HybridMuleBenchmarkResult(
        ablations=ablations,
        graph_benchmarks=graph_benchmarks,
        best_model_name=best_label,
        best_manifest=best_manifest,
        sage_embeddings_manifest=gnn["GRAPHSAGE"].embeddings_manifest,
        gat_embeddings_manifest=gnn["GAT"].embeddings_manifest,
        split_frames=enriched,
    )
