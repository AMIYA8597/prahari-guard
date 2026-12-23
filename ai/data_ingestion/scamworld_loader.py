"""ScamWorld synthetic dataset formal loader and validator."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from ai.data_ingestion.dataset_validation import validate_dataset
from ai.data_ingestion.manifests import build_dataset_manifest, write_dataset_manifest
from ai.reproducibility import AI_ROOT
from ai.schemas.dataset_schema import DatasetManifest, DatasetValidationReport

SCAMWORLD_REQUIRED_TXN_COLS: tuple[str, ...] = (
    "txn_id",
    "event_ts",
    "payer_account_ref",
    "payee_account_ref",
    "payer_institution",
    "payee_institution",
    "amount_paise",
    "currency",
    "rail",
    "channel",
    "ground_truth_label",
    "observed_label",
)


def ingest_scamworld_parquet(
    txn_parquet_path: str | Path,
    *,
    version: str = "scamworld-v1",
    generator_version: str = "scamworld-v1.0.0",
    manifest_dir: str | Path | None = None,
    extra: dict[str, Any] | None = None,
) -> tuple[pd.DataFrame, DatasetManifest, DatasetValidationReport]:
    """Validate a ScamWorld transaction Parquet file and emit a formal DatasetManifest.

    ``extra`` (e.g. the generator config) is merged into ``manifest.extra`` *before* the manifest
    is written, so the file on disk is complete.
    """
    path = Path(txn_parquet_path)
    if not path.exists():
        msg = f"ScamWorld transaction Parquet not found: {path}"
        raise FileNotFoundError(msg)

    df = pd.read_parquet(path)
    report = validate_dataset(
        df,
        dataset_name="scamworld",
        version=version,
        required_columns=SCAMWORLD_REQUIRED_TXN_COLS,
        id_column="txn_id",
        amount_column="amount_paise",
        timestamp_column="event_ts",
        currency_column="currency",
        allowed_currencies=("INR",),
        entity_columns=("payer_account_ref", "payee_account_ref", "payer_institution", "payee_institution"),
        label_column="ground_truth_label",
        allowed_labels=("LEGITIMATE", "HARD_NEGATIVE", "APP_SCAM", "MULE_TRANSFER"),
    )
    if not report.passed:
        msg = f"ScamWorld validation failed: {[c for c in report.checks if not c.passed]}"
        raise ValueError(msg)

    manifest = build_dataset_manifest(
        df,
        dataset_name="scamworld",
        version=version,
        stage="synthetic",
        artifact_path=path,
        timestamp_column="event_ts",
        label_column="ground_truth_label",
        generator_version=generator_version,
        extra={
            "observed_label_distribution": {
                str(k): int(v) for k, v in df["observed_label"].astype(str).value_counts().to_dict().items()
            },
            **(extra or {}),
        },
    )
    m_base = Path(manifest_dir) if manifest_dir else AI_ROOT / "data" / "manifests"
    write_dataset_manifest(manifest, m_base / f"scamworld_{version}.manifest.json")
    return df, manifest, report
