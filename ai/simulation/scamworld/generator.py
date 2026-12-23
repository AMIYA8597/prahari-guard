"""ScamWorld master dataset generator producing reproducible Parquet artifacts and manifests."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from ai.data_ingestion.scamworld_loader import ingest_scamworld_parquet
from ai.reproducibility import AI_ROOT
from ai.schemas.dataset_schema import DatasetManifest
from ai.simulation.scamworld.drift_scenarios import DRIFT_PRESETS, DriftScenarioParams
from ai.simulation.scamworld.graph_generator import generate_entity_relationships
from ai.simulation.scamworld.label_simulator import simulate_delayed_observed_labels
from ai.simulation.scamworld.mule_networks import designate_and_generate_mule_networks
from ai.simulation.scamworld.normal_behaviour import (
    build_synthetic_accounts,
    generate_normal_and_hard_negative_txns,
)
from ai.simulation.scamworld.scam_scenarios import generate_app_scam_scenarios

GENERATOR_VERSION = "scamworld-v1.1.0"


@dataclass(frozen=True, slots=True)
class ScamWorldConfig:
    seed: int = 42
    version: str = "scamworld-v1"
    num_accounts: int = 320
    num_days: int = 24
    start_ts: datetime = datetime(2026, 11, 1, 0, 0, tzinfo=UTC)
    drift_preset: str = "baseline"
    n_digital_arrest: int = 22
    n_investment_scam: int = 22


def scamworld_config_dict(cfg: ScamWorldConfig) -> dict[str, Any]:
    """JSON-safe generator config (incl. resolved drift parameters) for dataset manifests."""
    drift = DRIFT_PRESETS.get(cfg.drift_preset, DRIFT_PRESETS["baseline"])
    return {
        **{k: v.isoformat() if isinstance(v, datetime) else v for k, v in asdict(cfg).items()},
        "generator_version": GENERATOR_VERSION,
        "drift_params": asdict(drift),
    }


@dataclass(slots=True)
class ScamWorldDataset:
    transactions_df: pd.DataFrame
    accounts_df: pd.DataFrame
    relationships_df: pd.DataFrame
    manifest: DatasetManifest | None
    config: ScamWorldConfig


def generate_scamworld_dataset(
    config: ScamWorldConfig | None = None,
    *,
    persist: bool = False,
    output_dir: str | Path | None = None,
    manifest_dir: str | Path | None = None,
) -> ScamWorldDataset:
    """Deterministically generate a full ScamWorld synthetic UPI financial ecosystem."""
    cfg = config or ScamWorldConfig()
    drift: DriftScenarioParams = DRIFT_PRESETS.get(cfg.drift_preset, DRIFT_PRESETS["baseline"])
    rng = np.random.default_rng(cfg.seed)

    accounts = build_synthetic_accounts(rng, num_accounts=cfg.num_accounts, start_ts=cfg.start_ts)
    mule_accounts, mule_txns = designate_and_generate_mule_networks(
        rng,
        accounts=accounts,
        start_ts=cfg.start_ts,
        num_days=cfg.num_days,
        mule_fraction=drift.mule_fraction,
        dwell_scale=drift.dwell_scale,
        amount_scale=drift.amount_scale,
    )
    normal_txns = generate_normal_and_hard_negative_txns(
        rng,
        accounts=accounts,
        start_ts=cfg.start_ts,
        num_days=cfg.num_days,
        hard_negative_spike_mult=drift.hard_negative_spike_mult,
    )
    scam_txns = generate_app_scam_scenarios(
        rng,
        accounts=accounts,
        mule_accounts=mule_accounts,
        start_ts=cfg.start_ts,
        num_days=cfg.num_days,
        n_digital_arrest=cfg.n_digital_arrest,
        n_investment_scam=cfg.n_investment_scam,
        amount_scale=drift.amount_scale,
    )

    all_txns = normal_txns + mule_txns + scam_txns
    txns_df = pd.DataFrame(all_txns)
    txns_df["event_ts"] = pd.to_datetime(txns_df["event_ts"], utc=True)
    txns_df = txns_df.sort_values(["event_ts", "payer_account_ref", "payee_account_ref"]).reset_index(
        drop=True
    )
    txns_df.insert(0, "txn_id", [f"SW_{cfg.seed}_{i:07d}" for i in range(len(txns_df))])

    accounts_df = pd.DataFrame(
        [
            {
                "account_ref": a.account_ref,
                "customer_ref": a.customer_ref,
                "institution": a.institution,
                "persona": a.persona,
                "birth_year": a.birth_year,
                "opened_at": a.opened_at,
                "account_age_days": a.account_age_days,
                "account_type_class": a.account_type_class,
                "verified_merchant": a.verified_merchant,
                "declared_monthly_credit_paise": a.declared_monthly_credit_paise,
                "primary_device_id": a.primary_device_id,
                "primary_mobile_id": a.primary_mobile_id,
                "is_dormant_candidate": a.is_dormant_candidate,
                "is_mule_account": a.is_mule_account,
                "mule_typology": a.mule_typology,
                "is_hard_negative": a.is_hard_negative,
            }
            for a in accounts
        ]
    )
    accounts_df["opened_at"] = pd.to_datetime(accounts_df["opened_at"], utc=True)

    rels = generate_entity_relationships(rng, accounts=accounts, start_ts=cfg.start_ts)
    relationships_df = pd.DataFrame(rels)
    relationships_df["first_seen_ts"] = pd.to_datetime(relationships_df["first_seen_ts"], utc=True)
    relationships_df["last_seen_ts"] = pd.to_datetime(relationships_df["last_seen_ts"], utc=True)

    txns_df, accounts_df = simulate_delayed_observed_labels(rng, txns_df, accounts_df)

    manifest: DatasetManifest | None = None
    if persist:
        out_base = Path(output_dir) if output_dir else AI_ROOT / "data" / "synthetic" / "scamworld"
        out_base.mkdir(parents=True, exist_ok=True)
        txn_path = out_base / f"scamworld_{cfg.version}_txns.parquet"
        acct_path = out_base / f"scamworld_{cfg.version}_accounts.parquet"
        rel_path = out_base / f"scamworld_{cfg.version}_rels.parquet"
        txns_df.to_parquet(txn_path, index=False)
        accounts_df.to_parquet(acct_path, index=False)
        relationships_df.to_parquet(rel_path, index=False)

        _, manifest, _ = ingest_scamworld_parquet(
            txn_path,
            version=cfg.version,
            generator_version=GENERATOR_VERSION,
            manifest_dir=manifest_dir,
            extra={"scamworld_config": scamworld_config_dict(cfg)},
        )

    return ScamWorldDataset(
        transactions_df=txns_df,
        accounts_df=accounts_df,
        relationships_df=relationships_df,
        manifest=manifest,
        config=cfg,
    )
