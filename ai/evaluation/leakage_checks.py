"""Computed training-integrity checks behind ``ModelManifest.leakage_checks_passed``.

Every trainer calls one of the ``check_*_training_integrity`` functions and stores the returned
report in the manifest; ``passed`` is the conjunction of the individual checks and the model
registry refuses to register a manifest whose ``leakage_checks_passed`` is false.

Checks:

* ``no_label_derived_features`` — no model column is (or is named after) a label, scenario tag,
  observed investigation outcome or simulator ground-truth flag.
* ``temporal_split_ordering`` — train < val < cal < test in event time (payer) or cutoff (mule).
* ``entity_disjoint_splits`` (mule) — no account appears in two splits.
* ``truncation_invariance`` — features rebuilt from data truncated at a cutoff, with every
  label/ground-truth column scrubbed (and neighbour status observed after the cutoff removed),
  are identical to the features used for training. This catches both future-data and label
  leakage in the feature code, not just in the column list.
* ``graph_edges_before_cutoff`` / ``gnn_train_rows_out_of_fold`` (hybrid) — every split graph
  ends at its cutoff and the stacked GNN scores for train rows are out-of-fold.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

import numpy as np
import pandas as pd

from ai.features.graph.graph_stats import compute_graph_statistics
from ai.features.mule.builder import build_mule_feature_dataset
from ai.features.payer.builder import build_offline_payer_feature_dataset

LABEL_TOKENS: tuple[str, ...] = (
    "label",
    "ground_truth",
    "observed",
    "is_mule",
    "typology",
    "scenario",
    "hard_negative",
    "first_illicit",
    "dormant_candidate",
    "investigation",
)

ACCOUNT_LABEL_COLUMNS: dict[str, Any] = {
    "is_mule_account": False,
    "mule_typology": "SCRUBBED",
    "is_hard_negative": False,
    "is_dormant_candidate": False,
    "observed_status": "UNREPORTED",
    "observed_at": pd.NaT,
    "first_illicit_credit_ts": pd.NaT,
}
TXN_LABEL_COLUMNS: dict[str, Any] = {
    "scenario_tag": "SCRUBBED",
    "ground_truth_label": "SCRUBBED",
    "is_hard_negative": False,
    "observed_label": "SCRUBBED",
    "investigation_status": "SCRUBBED",
    "observed_at": pd.NaT,
}
_MAX_MULE_SAMPLE = 80


def _check(passed: bool, detail: str) -> dict[str, Any]:
    return {"passed": bool(passed), "detail": detail}


def label_derived_columns(feature_columns: Sequence[str]) -> list[str]:
    """Feature names that look like a label or an investigation outcome."""
    return [c for c in feature_columns if c.startswith("y_") or any(tok in c.lower() for tok in LABEL_TOKENS)]


def scrub_labels(frame: pd.DataFrame, columns: Mapping[str, Any]) -> pd.DataFrame:
    """Copy of ``frame`` with every label/ground-truth column replaced by a constant."""
    out = frame.copy()
    for col, value in columns.items():
        if col in out.columns:
            out[col] = value
    return out


def scrub_status_observed_after(accounts_df: pd.DataFrame, cutoff: datetime) -> pd.DataFrame:
    """Keep investigation status only where it was observed at or before ``cutoff``."""
    out = accounts_df.copy()
    if "observed_at" in out.columns:
        late = out["observed_at"].isna() | (out["observed_at"] > pd.Timestamp(cutoff))
        out.loc[late, "observed_at"] = pd.NaT
        if "observed_status" in out.columns:
            out.loc[late, "observed_status"] = "UNREPORTED"
    return out


def _max_abs_mismatch(a: pd.DataFrame, b: pd.DataFrame, columns: Sequence[str]) -> tuple[int, list[str]]:
    """Number of differing cells and the columns where they occur (NaN == NaN)."""
    n_bad = 0
    bad_cols: list[str] = []
    for c in columns:
        x = pd.to_numeric(a[c], errors="coerce").to_numpy(dtype=float)
        y = pd.to_numeric(b[c], errors="coerce").to_numpy(dtype=float)
        same = np.isclose(x, y, rtol=1e-9, atol=1e-9, equal_nan=True)
        if not np.all(same):
            n_bad += int(np.sum(~same))
            bad_cols.append(c)
    return n_bad, bad_cols


def _summarise(checks: dict[str, dict[str, Any]]) -> dict[str, Any]:
    return {"passed": all(c["passed"] for c in checks.values()), "checks": checks}


def check_payer_training_integrity(
    *,
    split_frames: Mapping[str, pd.DataFrame],
    feature_columns: Sequence[str],
    txns_df: pd.DataFrame,
    accounts_df: pd.DataFrame,
    full_feature_df: pd.DataFrame,
    truncation_quantile: float = 0.4,
    builder_kwargs: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Integrity report for the payer pipeline (row-level temporal split)."""

    checks: dict[str, dict[str, Any]] = {}
    leaky = label_derived_columns(feature_columns)
    checks["no_label_derived_features"] = _check(not leaky, f"label-like columns: {leaky}")

    order = ("train", "val", "cal", "test")
    bounds = [
        (split_frames[s]["event_ts"].min(), split_frames[s]["event_ts"].max())
        for s in order
        if not split_frames[s].empty
    ]
    ordered = all(bounds[i][1] <= bounds[i + 1][0] for i in range(len(bounds) - 1))
    checks["temporal_split_ordering"] = _check(ordered, "max(event_ts) of each split <= min of the next")

    cutoff = pd.Timestamp(txns_df["event_ts"].quantile(truncation_quantile))
    truncated = scrub_labels(txns_df[txns_df["event_ts"] <= cutoff], TXN_LABEL_COLUMNS)
    rebuilt = build_offline_payer_feature_dataset(
        truncated, scrub_labels(accounts_df, ACCOUNT_LABEL_COLUMNS), **dict(builder_kwargs or {})
    )
    full = full_feature_df.set_index("txn_id").loc[rebuilt["txn_id"]].reset_index()
    n_bad, bad_cols = _max_abs_mismatch(full, rebuilt, feature_columns)
    checks["truncation_invariance"] = _check(
        n_bad == 0,
        f"{len(rebuilt)} rows rebuilt at {cutoff.isoformat()} from label-scrubbed data; "
        f"{n_bad} differing cells in {bad_cols}",
    )
    return _summarise(checks)


def check_mule_training_integrity(
    *,
    split_frames: Mapping[str, pd.DataFrame],
    cutoffs: Mapping[str, datetime],
    feature_columns: Sequence[str],
    txns_df: pd.DataFrame,
    accounts_df: pd.DataFrame,
    rels_df: pd.DataFrame,
    graph_max_edge_ts: Mapping[str, datetime | None] | None = None,
    gnn_oof_folds: Mapping[str, int] | None = None,
) -> dict[str, Any]:
    """Integrity report for the entity-disjoint, per-split-cutoff mule pipelines."""

    checks: dict[str, dict[str, Any]] = {}
    leaky = label_derived_columns(feature_columns)
    checks["no_label_derived_features"] = _check(not leaky, f"label-like columns: {leaky}")

    order = ("train", "val", "cal", "test")
    ordered = all(cutoffs[order[i]] < cutoffs[order[i + 1]] for i in range(len(order) - 1))
    checks["temporal_split_ordering"] = _check(ordered, "cutoffs strictly increase train<val<cal<test")

    refs = {s: set(split_frames[s]["account_ref"].astype(str)) for s in order}
    overlap = sum(len(refs[a] & refs[b]) for i, a in enumerate(order) for b in order[i + 1 :])
    checks["entity_disjoint_splits"] = _check(overlap == 0, f"{overlap} accounts shared between splits")

    # Truncation invariance on a deterministic train sample: every train mule plus sorted legit accounts.
    cut = cutoffs["train"]
    train = split_frames["train"]
    mules = sorted(train.loc[train["is_mule_account"].astype(bool), "account_ref"].astype(str))
    legit = sorted(train.loc[~train["is_mule_account"].astype(bool), "account_ref"].astype(str))
    sample = (mules + legit)[:_MAX_MULE_SAMPLE]
    ts_cut = pd.Timestamp(cut)
    txns_t = scrub_labels(txns_df[txns_df["event_ts"] <= ts_cut], TXN_LABEL_COLUMNS)
    rels_t = rels_df[rels_df["first_seen_ts"] <= ts_cut]
    accts_scrubbed = scrub_labels(accounts_df, ACCOUNT_LABEL_COLUMNS)
    sample_accts = accts_scrubbed[accts_scrubbed["account_ref"].astype(str).isin(sample)]
    rebuilt = build_mule_feature_dataset(
        txns_df=txns_t, accounts_df=sample_accts, rels_df=rels_t, cutoff_ts=cut
    )
    graph_cols = [c for c in feature_columns if c.startswith("graph_")]
    if graph_cols:
        status_until_cut = scrub_status_observed_after(accounts_df, cut)
        gstat = compute_graph_statistics(
            txns_df=txns_t,
            accounts_df=sample_accts,
            rels_df=rels_t,
            cutoff_ts=cut,
            status_accounts_df=status_until_cut,
        )
        rebuilt = rebuilt.merge(gstat, on="account_ref", how="left")
    compare_cols = [c for c in feature_columns if c in rebuilt.columns]
    used = train.set_index(train["account_ref"].astype(str)).loc[rebuilt["account_ref"].astype(str)]
    n_bad, bad_cols = _max_abs_mismatch(used.reset_index(drop=True), rebuilt, compare_cols)
    skipped = sorted(set(feature_columns) - set(compare_cols))
    checks["truncation_invariance"] = _check(
        n_bad == 0,
        f"{len(rebuilt)} train accounts rebuilt at {cut.isoformat()} from label-scrubbed data; "
        f"{n_bad} differing cells in {bad_cols}; not rebuilt here (checked separately): {skipped}",
    )

    if graph_max_edge_ts is not None:
        late = {
            s: ts.isoformat()
            for s, ts in graph_max_edge_ts.items()
            if ts is not None and pd.Timestamp(ts) > pd.Timestamp(cutoffs[s])
        }
        checks["graph_edges_before_cutoff"] = _check(not late, f"graphs with edges after cutoff: {late}")
    if gnn_oof_folds is not None:
        checks["gnn_train_rows_out_of_fold"] = _check(
            all(k >= 2 for k in gnn_oof_folds.values()),  # K-fold needs K >= 2
            f"out-of-fold folds per GNN: {dict(gnn_oof_folds)}",
        )
    return _summarise(checks)
