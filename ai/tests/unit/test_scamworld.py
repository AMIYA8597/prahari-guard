"""Unit tests for Milestone 3: ScamWorld simulator determinism, hard negatives, labels, and drift."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from ai.simulation.scamworld.evaluation_truth import extract_evaluation_truth
from ai.simulation.scamworld.generator import ScamWorldConfig, generate_scamworld_dataset


def test_scamworld_reproducibility_same_seed() -> None:
    cfg = ScamWorldConfig(seed=101, version="test-repro", num_accounts=120, num_days=12)
    ds1 = generate_scamworld_dataset(cfg)
    ds2 = generate_scamworld_dataset(cfg)

    assert len(ds1.transactions_df) == len(ds2.transactions_df)
    assert ds1.transactions_df["txn_id"].tolist() == ds2.transactions_df["txn_id"].tolist()
    assert ds1.transactions_df["amount_paise"].tolist() == ds2.transactions_df["amount_paise"].tolist()
    assert ds1.accounts_df["is_mule_account"].tolist() == ds2.accounts_df["is_mule_account"].tolist()


def test_scamworld_typologies_hard_negatives_and_no_real_pii(tmp_path: Path) -> None:
    cfg = ScamWorldConfig(seed=42, version="test-full", num_accounts=200, num_days=16)
    ds = generate_scamworld_dataset(
        cfg,
        persist=True,
        output_dir=tmp_path / "synth",
        manifest_dir=tmp_path / "manifests",
    )
    txns = ds.transactions_df
    accts = ds.accounts_df
    rels = ds.relationships_df

    assert ds.manifest is not None
    # v1.1.0: mule background activity, legit dormancy, household shared entities, opened_at fix.
    assert ds.manifest.generator_version == "scamworld-v1.1.0"

    # Ground truth includes legitimate, hard negatives, APP scams, and mule transfers
    labels = set(txns["ground_truth_label"].unique())
    assert {"LEGITIMATE", "HARD_NEGATIVE", "APP_SCAM", "MULE_TRANSFER"}.issubset(labels)

    # All 5 mule typologies represented
    typologies = set(accts["mule_typology"].unique())
    assert {"FAN_IN", "FAN_OUT", "SCATTER_GATHER", "DORMANT_REACTIVATED", "SLOW_AND_LOW"}.issubset(typologies)

    # Institutions strictly fictional PRBA..PRBD
    assert set(accts["institution"].unique()).issubset({"PRBA", "PRBB", "PRBC", "PRBD"})
    assert set(rels["rel_type"].unique()).issuperset(
        {"USED_DEVICE", "SHARED_MOBILE_IDENTIFIER", "BELONGS_TO_INSTITUTION"}
    )

    # Ground truth vs delayed observed label separation
    truth = extract_evaluation_truth(
        txns,
        accts,
        as_of_ts=cfg.start_ts + timedelta(days=5),
    )
    pt = truth["payer_truth"]
    assert int(pt["y_observed_as_of"].sum()) <= int(pt["y_observed"].sum())
    assert int(pt["y_observed"].sum()) < int(pt["y_ground_truth"].sum())


def test_scamworld_drift_presets_shift_distributions() -> None:
    base = generate_scamworld_dataset(
        ScamWorldConfig(seed=42, num_accounts=150, num_days=12, drift_preset="baseline")
    )
    smurf = generate_scamworld_dataset(
        ScamWorldConfig(seed=42, num_accounts=150, num_days=12, drift_preset="amount_smurfing")
    )
    base_scam_med = base.transactions_df.loc[
        base.transactions_df["ground_truth_label"] == "APP_SCAM", "amount_paise"
    ].median()
    smurf_scam_med = smurf.transactions_df.loc[
        smurf.transactions_df["ground_truth_label"] == "APP_SCAM", "amount_paise"
    ].median()
    assert smurf_scam_med < base_scam_med
