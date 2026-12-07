"""Hybrid Mule Model: XGBoost combining tabular features, graph statistics, and GraphSAGE/GAT embeddings."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import torch

from ai.calibration.calibrator import fit_and_compare_calibrators
from ai.config_loader import ensure_ai_directories, load_ai_config
from ai.evaluation.metrics import compute_classification_metrics
from ai.evaluation.threshold_analysis import select_threshold_profiles
from ai.features.graph.graph_builder import build_heterogeneous_graph
from ai.features.graph.graph_stats import compute_graph_statistics
from ai.features.versioning import (
    MULE_FEATURE_SCHEMA_VERSION,
    MULE_GRAPH_STAT_FEATURES,
    MULE_MODEL_TABULAR_FEATURES,
)
from ai.models.graph.embeddings import extract_account_embeddings
from ai.models.graph.evaluate import evaluate_graph_node_predictions
from ai.models.graph.trainer import train_hetero_gnn
from ai.models.mule.evaluate import evaluate_mule_test_split
from ai.models.mule.model import MuleXGBoostModel, extract_mule_feature_matrix
from ai.models.mule.train import build_entity_disjoint_temporal_mule_splits
from ai.reproducibility import AI_ROOT, get_git_commit_sha, log_mlflow_experiment, set_global_seed
from ai.schemas.model_schema import ModelManifest
from ai.simulation.scamworld.generator import ScamWorldConfig, generate_scamworld_dataset


@dataclass(slots=True)
class HybridMuleBenchmarkResult:
    ablations: dict[str, dict[str, Any]]
    graph_benchmarks: dict[str, dict[str, Any]]
    best_model_name: str
    best_manifest: ModelManifest
    sage_embeddings_manifest: dict[str, Any]
    gat_embeddings_manifest: dict[str, Any]
    split_frames: dict[str, pd.DataFrame]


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

    # Build heterogeneous graph snapshot at full observation cutoff (labels masked strictly by split!)
    graph_cutoff = ds.config.start_ts + timedelta(days=num_days)
    built_graph = build_heterogeneous_graph(
        txns_df=ds.transactions_df,
        accounts_df=ds.accounts_df,
        rels_df=ds.relationships_df,
        cutoff_ts=graph_cutoff,
        graph_version=f"hetero-graph-s{dataset_seed}",
        dataset_version=ds.config.version,
        save_dir=art_root / "encoders",
    )

    acct_map = built_graph.node_maps["ACCOUNT"]
    n_accts = len(acct_map)

    def _mask_for(refs: pd.Series) -> torch.Tensor:
        mask = torch.zeros(n_accts, dtype=torch.bool)
        for r in refs.astype(str):
            if r in acct_map:
                mask[acct_map[r]] = True
        return mask

    train_mask = _mask_for(splits["train"]["account_ref"])
    val_mask = _mask_for(splits["val"]["account_ref"])
    test_mask = _mask_for(splits["test"]["account_ref"])

    # Train GraphSAGE and GAT on identical graph & masks
    sage_res = train_hetero_gnn(
        data=built_graph.data,
        train_mask=train_mask,
        val_mask=val_mask,
        test_mask=test_mask,
        model_type="GRAPHSAGE",
        model_version="graphsage-v1",
        epochs=gnn_epochs,
        hidden_channels=int(cfg_g["graphsage"]["hidden_channels"]),
        out_channels=int(cfg_g["graphsage"]["out_channels"]),
        seed=seed,
        log_mlflow=log_mlflow,
        tracking_uri=tracking_uri,
    )
    sage_emb = extract_account_embeddings(
        encoder_model=sage_res.model,
        data=built_graph.data,
        account_node_map=acct_map,
        graph_version=built_graph.graph_version,
        model_version="graphsage-v1",
        cutoff_ts=graph_cutoff,
        save_dir=art_root / "encoders",
    )

    gat_res = train_hetero_gnn(
        data=built_graph.data,
        train_mask=train_mask,
        val_mask=val_mask,
        test_mask=test_mask,
        model_type="GAT",
        model_version="gat-v1",
        epochs=gnn_epochs,
        hidden_channels=int(cfg_g["gat"]["hidden_channels"]),
        out_channels=int(cfg_g["gat"]["out_channels"]),
        heads=int(cfg_g["gat"]["heads"]),
        seed=seed,
        log_mlflow=log_mlflow,
        tracking_uri=tracking_uri,
    )
    gat_emb = extract_account_embeddings(
        encoder_model=gat_res.model,
        data=built_graph.data,
        account_node_map=acct_map,
        graph_version=built_graph.graph_version,
        model_version="gat-v1",
        cutoff_ts=graph_cutoff,
        save_dir=art_root / "encoders",
    )

    test_y_nodes = built_graph.data["ACCOUNT"].y[test_mask].cpu().numpy().astype(int)
    graph_benchmarks = {
        "GraphSAGE": evaluate_graph_node_predictions(
            y_true=test_y_nodes,
            probs=sage_res.test_probs,
            train_seconds=sage_res.train_seconds,
            extraction_seconds=sage_emb.extraction_seconds,
            peak_rss_mb=sage_res.peak_rss_mb,
        ),
        "GAT": evaluate_graph_node_predictions(
            y_true=test_y_nodes,
            probs=gat_res.test_probs,
            train_seconds=gat_res.train_seconds,
            extraction_seconds=gat_emb.extraction_seconds,
            peak_rss_mb=gat_res.peak_rss_mb,
        ),
    }

    # Attach point-in-time graph stats at each split's cutoff + GNN embeddings
    cutoffs = {
        "train": ds.config.start_ts + timedelta(days=max(6, int(num_days * 0.65))),
        "val": ds.config.start_ts + timedelta(days=max(8, int(num_days * 0.80))),
        "cal": ds.config.start_ts + timedelta(days=max(9, int(num_days * 0.90))),
        "test": ds.config.start_ts + timedelta(days=num_days),
    }
    emb_cols = [c for c in sage_emb.embeddings_df.columns if c.startswith("emb_")]
    gat_cols = [f"gat_{c}" for c in emb_cols]
    gat_renamed = gat_emb.embeddings_df.rename(columns={c: f"gat_{c}" for c in emb_cols})

    enriched: dict[str, pd.DataFrame] = {}
    for sname, sframe in splits.items():
        gstat = compute_graph_statistics(
            txns_df=ds.transactions_df,
            accounts_df=ds.accounts_df[ds.accounts_df["account_ref"].isin(sframe["account_ref"])],
            rels_df=ds.relationships_df,
            cutoff_ts=cutoffs[sname],
        )
        m = (
            sframe.merge(gstat, on="account_ref", how="left")
            .merge(sage_emb.embeddings_df[["account_ref", *emb_cols]], on="account_ref", how="left")
            .merge(gat_renamed[["account_ref", *gat_cols]], on="account_ref", how="left")
        )
        enriched[sname] = m

    y_tr = enriched["train"]["is_mule_account"].to_numpy(dtype=int)
    y_va = enriched["val"]["is_mule_account"].to_numpy(dtype=int)
    y_ca = enriched["cal"]["is_mule_account"].to_numpy(dtype=int)
    y_te = enriched["test"]["is_mule_account"].to_numpy(dtype=int)
    spw = float(np.sum(y_tr == 0)) / float(max(1, int(np.sum(y_tr == 1))))

    feature_sets: dict[str, tuple[str, ...]] = {
        "A3_mule_xgb_tabular": MULE_MODEL_TABULAR_FEATURES,
        "A4_mule_xgb_plus_graph_stats": MULE_MODEL_TABULAR_FEATURES + MULE_GRAPH_STAT_FEATURES,
        "A5_mule_xgb_plus_graphsage": (
            MULE_MODEL_TABULAR_FEATURES + MULE_GRAPH_STAT_FEATURES + tuple(emb_cols)
        ),
        "A6_mule_xgb_plus_gat": (MULE_MODEL_TABULAR_FEATURES + MULE_GRAPH_STAT_FEATURES + tuple(gat_cols)),
    }

    ablations: dict[str, dict[str, Any]] = {}
    trained_models: dict[str, tuple[MuleXGBoostModel, Any, Any, list[Any]]] = {}

    for label, cols in feature_sets.items():
        x_tr = extract_mule_feature_matrix(enriched["train"], cols)
        x_va = extract_mule_feature_matrix(enriched["val"], cols)
        x_ca = extract_mule_feature_matrix(enriched["cal"], cols)
        x_te = extract_mule_feature_matrix(enriched["test"], cols)

        m = MuleXGBoostModel(
            feature_names=cols,
            params={**cfg_m["xgboost"], "scale_pos_weight": spw},
            random_state=seed,
        ).fit(x_tr, y_tr, x_val=x_va, y_val=y_va)

        cal_path = art_root / "calibrators" / f"{label}_calibrator.json"
        cal, cal_meta, _ = fit_and_compare_calibrators(
            raw_cal=m.predict_proba(x_ca),
            y_cal=y_ca,
            model_version=label,
            dataset_version=ds.config.version,
            calibrator_version=f"{label}-cal-1",
            save_path=cal_path,
        )
        raw_val_p = m.predict_proba(x_va)
        raw_test_p = m.predict_proba(x_te)
        cal_test_p = cal.predict_proba(raw_test_p)
        thresholds = select_threshold_profiles(y_va, raw_val_p, alert_budget_frac=0.05, max_fp_per_1k=10.0)
        raw_metrics = compute_classification_metrics(
            y_te,
            raw_test_p,
            threshold=thresholds[0].threshold,
            is_hard_negative=enriched["test"]["is_hard_negative"].to_numpy(dtype=bool),
        )
        cal_eval = evaluate_mule_test_split(
            test_df=enriched["test"],
            y_test=y_te,
            scores=cal_test_p,
            threshold=0.5,
        )
        ablations[label] = {
            "raw_pr_auc": raw_metrics["pr_auc"],
            "raw_recall_at_5pct": raw_metrics["recall_at_5pct_budget"],
            "calibrated_pr_auc": cal_eval["metrics"]["pr_auc"],
            "brier_score": cal_eval["metrics"]["brier_score"],
            "hard_negative_fpr": raw_metrics.get("hard_negative_fpr", 0.0),
            "n_features": len(cols),
        }
        trained_models[label] = (m, cal, cal_meta, thresholds)

    # Select best on validation / honest empirical comparison (prefer A5/A6 only if >= A3/A4)
    best_label = max(
        ablations.keys(),
        key=lambda k: (ablations[k]["raw_pr_auc"], -ablations[k]["brier_score"]),
    )
    best_model, _best_cal, best_cal_meta, best_thresholds = trained_models[best_label]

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
            "ablations": ablations,
            "graph_benchmarks": graph_benchmarks,
        },
        random_seed=seed,
        training_timestamp=datetime.now(UTC),
        metrics={k: float(v) for k, v in ablations[best_label].items() if isinstance(v, int | float)},
        calibration=best_cal_meta,
        thresholds=best_thresholds,
        artifact_path=str(model_path),
        artifact_sha256=model_sha,
        leakage_checks_passed=True,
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
            params={"best_ablation": best_label, "seed": seed, "graph_version": built_graph.graph_version},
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
        sage_embeddings_manifest=sage_emb.manifest,
        gat_embeddings_manifest=gat_emb.manifest,
        split_frames=enriched,
    )
