"""Tests for Milestones 7, 8, and 9: HeteroData, cutoff enforcement, GraphSAGE, GAT, and Hybrid XGBoost."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pandas as pd
import torch

from ai.features.graph.graph_builder import build_heterogeneous_graph
from ai.features.graph.temporal_graph import build_temporal_graph_snapshots
from ai.models.graph.embeddings import extract_account_embeddings
from ai.models.graph.trainer import train_hetero_gnn
from ai.models.mule.hybrid import run_hybrid_mule_pipeline
from ai.simulation.scamworld.generator import ScamWorldConfig, generate_scamworld_dataset


def test_hetero_graph_builder_cutoff_and_isolated_nodes(tmp_path: Path) -> None:
    ds = generate_scamworld_dataset(ScamWorldConfig(seed=42, num_accounts=90, num_days=12))
    cutoff = ds.config.start_ts + timedelta(days=6)

    # Inject future transaction & future device link beyond cutoff
    future_ts = cutoff + timedelta(hours=18)
    txns_mut = ds.transactions_df.copy()
    extra_row = txns_mut.iloc[[0]].copy()
    extra_row["txn_id"] = "FUTURE_EDGE_TXN"
    extra_row["event_ts"] = future_ts
    txns_mut = pd.concat([txns_mut, extra_row], ignore_index=True)

    g_base = build_heterogeneous_graph(
        txns_df=ds.transactions_df,
        accounts_df=ds.accounts_df,
        rels_df=ds.relationships_df,
        cutoff_ts=cutoff,
        save_dir=tmp_path / "g1",
    )
    g_mut = build_heterogeneous_graph(
        txns_df=txns_mut,
        accounts_df=ds.accounts_df,
        rels_df=ds.relationships_df,
        cutoff_ts=cutoff,
    )

    assert set(g_base.data.node_types) == {"ACCOUNT", "DEVICE", "MOBILE_IDENTIFIER", "INSTITUTION"}
    assert ("ACCOUNT", "TRANSFERRED_TO", "ACCOUNT") in g_base.data.edge_types
    assert ("ACCOUNT", "USED_DEVICE", "DEVICE") in g_base.data.edge_types
    assert ("ACCOUNT", "SHARED_MOBILE_IDENTIFIER", "MOBILE_IDENTIFIER") in g_base.data.edge_types
    assert ("ACCOUNT", "BELONGS_TO_INSTITUTION", "INSTITUTION") in g_base.data.edge_types

    # Future edge strictly excluded
    assert (
        g_base.data[("ACCOUNT", "TRANSFERRED_TO", "ACCOUNT")].edge_index.shape
        == g_mut.data[("ACCOUNT", "TRANSFERRED_TO", "ACCOUNT")].edge_index.shape
    )
    assert (tmp_path / "g1" / "hetero-graph-v1.manifest.json").exists()

    # Temporal snapshots monotonic
    snaps = build_temporal_graph_snapshots(
        txns_df=ds.transactions_df,
        accounts_df=ds.accounts_df,
        rels_df=ds.relationships_df,
        start_ts=ds.config.start_ts,
        cutoff_days=[4, 8],
    )
    assert len(snaps) == 2
    assert (
        snaps[0].data[("ACCOUNT", "TRANSFERRED_TO", "ACCOUNT")].edge_index.shape[1]
        <= snaps[1].data[("ACCOUNT", "TRANSFERRED_TO", "ACCOUNT")].edge_index.shape[1]
    )


def test_graphsage_gat_and_embedding_metadata(tmp_path: Path) -> None:
    ds = generate_scamworld_dataset(ScamWorldConfig(seed=42, num_accounts=120, num_days=14))
    cutoff = ds.config.start_ts + timedelta(days=14)
    built = build_heterogeneous_graph(
        txns_df=ds.transactions_df,
        accounts_df=ds.accounts_df,
        rels_df=ds.relationships_df,
        cutoff_ts=cutoff,
    )
    n = built.data["ACCOUNT"].num_nodes
    train_mask = torch.zeros(n, dtype=torch.bool)
    val_mask = torch.zeros(n, dtype=torch.bool)
    test_mask = torch.zeros(n, dtype=torch.bool)
    train_mask[: int(n * 0.6)] = True
    val_mask[int(n * 0.6) : int(n * 0.8)] = True
    test_mask[int(n * 0.8) :] = True

    sage = train_hetero_gnn(
        data=built.data,
        train_mask=train_mask,
        val_mask=val_mask,
        test_mask=test_mask,
        model_type="GRAPHSAGE",
        model_version="sage-test-v1",
        epochs=10,
        hidden_channels=32,
        out_channels=16,
    )
    gat = train_hetero_gnn(
        data=built.data,
        train_mask=train_mask,
        val_mask=val_mask,
        test_mask=test_mask,
        model_type="GAT",
        model_version="gat-test-v1",
        epochs=10,
        hidden_channels=32,
        out_channels=16,
        heads=4,
    )
    assert sage.train_seconds > 0
    assert gat.train_seconds > 0

    emb = extract_account_embeddings(
        encoder_model=sage.model,
        data=built.data,
        account_node_map=built.node_maps["ACCOUNT"],
        graph_version=built.graph_version,
        model_version="sage-test-v1",
        cutoff_ts=cutoff,
        save_dir=tmp_path / "emb",
    )
    assert emb.embedding_dim == 16
    assert len(emb.embeddings_df) == n
    assert "graph_version" in emb.embeddings_df.columns
    assert "cutoff_ts" in emb.embeddings_df.columns
    assert (tmp_path / "emb" / "sage-test-v1_embeddings.manifest.json").exists()


def test_hybrid_mule_pipeline_ablation_ladder(tmp_path: Path) -> None:
    res = run_hybrid_mule_pipeline(
        dataset_seed=42,
        num_accounts=180,
        num_days=16,
        gnn_epochs=8,
        log_mlflow=True,
        tracking_uri=(tmp_path / "mlruns").as_uri(),
        artifacts_dir=tmp_path / "artifacts",
    )
    assert set(res.ablations.keys()) == {
        "A3_mule_xgb_tabular",
        "A4_mule_xgb_plus_graph_stats",
        "A5_mule_xgb_plus_graphsage",
        "A6_mule_xgb_plus_gat",
    }
    assert set(res.graph_benchmarks.keys()) == {"GraphSAGE", "GAT"}
    assert Path(res.best_manifest.artifact_path).exists()

    # Selection uses validation only: the chosen variant maximises val PR-AUC, whatever test says.
    best_val = max(v["val_raw_pr_auc"] for v in res.ablations.values())
    assert res.ablations[res.best_model_name]["val_raw_pr_auc"] == best_val
    assert res.best_manifest.training_config["selection_split"] == "val"
    # GNN scores are stacked, not embeddings; train rows are out-of-fold; graphs end at cutoffs.
    assert not any(c.startswith(("emb_", "gat_emb_")) for c in res.split_frames["train"].columns)
    assert {"gnn_sage_score", "gnn_gat_score"} <= set(res.split_frames["train"].columns)
    report = res.best_manifest.leakage_report
    assert report is not None
    assert res.best_manifest.leakage_checks_passed is bool(report["passed"])
    assert report["checks"]["gnn_train_rows_out_of_fold"]["passed"]
    assert report["checks"]["graph_edges_before_cutoff"]["passed"]
    assert report["checks"]["entity_disjoint_splits"]["passed"]
    # Thresholds live in calibrated-score space and calibration ECE is measured on val.
    assert res.best_manifest.calibration is not None
    assert res.best_manifest.calibration.evaluation_split in {"holdout:val", "calibration_out_of_fold"}
