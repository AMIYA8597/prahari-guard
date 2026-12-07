"""PaySim mobile-money synthetic dataset formal ingestion pipeline."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pandas as pd

from ai.data_ingestion.dataset_validation import validate_dataset
from ai.data_ingestion.manifests import build_dataset_manifest, write_dataset_manifest
from ai.reproducibility import AI_ROOT, sha256_file
from ai.schemas.dataset_schema import DatasetManifest, DatasetValidationReport

PAYSIM_REQUIRED_COLS: tuple[str, ...] = (
    "step",
    "type",
    "amount",
    "nameOrig",
    "oldbalanceOrg",
    "newbalanceOrig",
    "nameDest",
    "oldbalanceDest",
    "newbalanceDest",
    "isFraud",
    "isFlaggedFraud",
)

# Synthetic reference anchor used strictly to convert PaySim 1-hour relative steps into monotonic timestamps.
_PAYSIM_RELATIVE_EPOCH = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)


def _pseudo(prefix: str, raw: str) -> str:
    return f"{prefix}_{hashlib.sha256(raw.encode()).hexdigest()[:12]}"


def ingest_paysim_csv(
    raw_csv_path: str | Path,
    *,
    version: str = "paysim-v1",
    output_dir: str | Path | None = None,
    manifest_dir: str | Path | None = None,
) -> tuple[pd.DataFrame, DatasetManifest, DatasetValidationReport]:
    """Ingest raw PaySim CSV without modifying source files; emit processed Parquet + manifest."""
    raw_path = Path(raw_csv_path)
    if not raw_path.exists():
        msg = f"PaySim raw file not found: {raw_path}"
        raise FileNotFoundError(msg)

    raw_checksum = sha256_file(raw_path)
    df_raw = pd.read_csv(raw_path)

    missing = [c for c in PAYSIM_REQUIRED_COLS if c not in df_raw.columns]
    if missing:
        msg = f"PaySim CSV missing expected columns: {missing}"
        raise ValueError(msg)

    steps = pd.to_numeric(df_raw["step"], errors="coerce").astype("Int64")
    timestamps = [_PAYSIM_RELATIVE_EPOCH + timedelta(hours=int(s)) if pd.notna(s) else pd.NaT for s in steps]

    norm = pd.DataFrame(
        {
            "txn_id": [f"PAYSIM_{i:09d}" for i in range(len(df_raw))],
            "step_hour": steps,
            "event_ts": pd.to_datetime(timestamps, utc=True),
            "txn_type": df_raw["type"].astype(str).str.upper(),
            "payer_account_ref": df_raw["nameOrig"].astype(str).map(lambda x: _pseudo("PS_ORIG", x)),
            "payee_account_ref": df_raw["nameDest"].astype(str).map(lambda x: _pseudo("PS_DEST", x)),
            "amount_minor_units": (pd.to_numeric(df_raw["amount"], errors="coerce") * 100.0)
            .round()
            .astype("Int64"),
            "currency": "SYNTH_UNIT",
            "oldbalance_orig_minor": (pd.to_numeric(df_raw["oldbalanceOrg"], errors="coerce") * 100.0)
            .round()
            .astype("Int64"),
            "newbalance_orig_minor": (pd.to_numeric(df_raw["newbalanceOrig"], errors="coerce") * 100.0)
            .round()
            .astype("Int64"),
            "ground_truth_label": pd.to_numeric(df_raw["isFraud"], errors="coerce").astype("Int64"),
            "observed_flag_label": pd.to_numeric(df_raw["isFlaggedFraud"], errors="coerce").astype("Int64"),
            "is_app_scam_label": False,
        }
    )

    report = validate_dataset(
        norm,
        dataset_name="paysim",
        version=version,
        required_columns=(
            "txn_id",
            "event_ts",
            "payer_account_ref",
            "payee_account_ref",
            "amount_minor_units",
            "currency",
            "ground_truth_label",
        ),
        id_column="txn_id",
        amount_column="amount_minor_units",
        timestamp_column="event_ts",
        currency_column="currency",
        allowed_currencies=("SYNTH_UNIT",),
        entity_columns=("payer_account_ref", "payee_account_ref"),
        label_column="ground_truth_label",
        allowed_labels=(0, 1),
    )
    if not report.passed:
        msg = f"PaySim validation failed: {[c for c in report.checks if not c.passed]}"
        raise ValueError(msg)

    out_base = Path(output_dir) if output_dir else AI_ROOT / "data" / "processed" / "paysim"
    out_base.mkdir(parents=True, exist_ok=True)
    parquet_path = out_base / f"paysim_{version}.parquet"
    norm.to_parquet(parquet_path, index=False)

    manifest = build_dataset_manifest(
        norm,
        dataset_name="paysim",
        version=version,
        stage="processed",
        artifact_path=parquet_path,
        timestamp_column="event_ts",
        label_column="ground_truth_label",
        extra={
            "raw_file": raw_path.name,
            "raw_sha256": raw_checksum,
            "relative_step_epoch_note": (
                "Timestamps are relative hour offsets from synthetic anchor 2026-01-01T00:00Z."
            ),
            "is_app_scam_label_supported": False,
        },
    )
    m_base = Path(manifest_dir) if manifest_dir else AI_ROOT / "data" / "manifests"
    write_dataset_manifest(manifest, m_base / f"paysim_{version}.manifest.json")
    return norm, manifest, report
