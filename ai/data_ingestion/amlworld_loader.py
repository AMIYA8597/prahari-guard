"""AMLworld (IBM Transactions for Anti Money Laundering) formal ingestion pipeline."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pandas as pd

from ai.data_ingestion.dataset_validation import validate_dataset
from ai.data_ingestion.manifests import build_dataset_manifest, write_dataset_manifest
from ai.reproducibility import AI_ROOT, sha256_file
from ai.schemas.dataset_schema import DatasetManifest, DatasetValidationReport

AMLWORLD_REQUIRED_COLS: tuple[str, ...] = (
    "Timestamp",
    "From Bank",
    "Account",
    "To Bank",
    "Account.1",
    "Amount Received",
    "Receiving Currency",
    "Amount Paid",
    "Payment Currency",
    "Payment Format",
    "Is Laundering",
)


def _pseudonymise(prefix: str, value: str) -> str:
    digest = hashlib.sha256(f"{prefix}:{value}".encode()).hexdigest()[:12]
    return f"{prefix}_{digest}"


def ingest_amlworld_csv(
    raw_csv_path: str | Path,
    *,
    version: str = "amlworld-v1",
    output_dir: str | Path | None = None,
    manifest_dir: str | Path | None = None,
) -> tuple[pd.DataFrame, DatasetManifest, DatasetValidationReport]:
    """Ingest raw AMLworld CSV without mutating source files, emitting normalized Parquet + manifest."""
    raw_path = Path(raw_csv_path)
    if not raw_path.exists():
        msg = f"AMLworld raw file not found: {raw_path}"
        raise FileNotFoundError(msg)

    raw_checksum = sha256_file(raw_path)
    df_raw = pd.read_csv(raw_path)

    missing = [c for c in AMLWORLD_REQUIRED_COLS if c not in df_raw.columns]
    if missing:
        msg = f"AMLworld CSV missing expected columns: {missing}"
        raise ValueError(msg)

    norm = pd.DataFrame(
        {
            "txn_id": [f"AML_{i:09d}" for i in range(len(df_raw))],
            "event_ts": pd.to_datetime(df_raw["Timestamp"], utc=True, errors="coerce"),
            "payer_institution": df_raw["From Bank"].astype(str).map(lambda x: f"AML_BK_{x}"),
            "payer_account_ref": [
                _pseudonymise("AML_ACC", f"{b}:{a}")
                for b, a in zip(df_raw["From Bank"].astype(str), df_raw["Account"].astype(str), strict=True)
            ],
            "payee_institution": df_raw["To Bank"].astype(str).map(lambda x: f"AML_BK_{x}"),
            "payee_account_ref": [
                _pseudonymise("AML_ACC", f"{b}:{a}")
                for b, a in zip(df_raw["To Bank"].astype(str), df_raw["Account.1"].astype(str), strict=True)
            ],
            "amount_minor_units": (pd.to_numeric(df_raw["Amount Paid"], errors="coerce") * 100.0)
            .round()
            .astype("Int64"),
            "currency": df_raw["Payment Currency"].astype(str).str.upper(),
            "payment_format": df_raw["Payment Format"].astype(str),
            "ground_truth_label": pd.to_numeric(df_raw["Is Laundering"], errors="coerce").astype("Int64"),
        }
    )

    report = validate_dataset(
        norm,
        dataset_name="amlworld",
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
        allowed_currencies=("US DOLLAR", "USD", "EURO", "EUR", "RUPEE", "INR", "YUAN", "UK POUND", "YEN"),
        entity_columns=("payer_account_ref", "payee_account_ref"),
        label_column="ground_truth_label",
        allowed_labels=(0, 1),
    )
    if not report.passed:
        msg = f"AMLworld validation failed: {[c for c in report.checks if not c.passed]}"
        raise ValueError(msg)

    out_base = Path(output_dir) if output_dir else AI_ROOT / "data" / "processed" / "amlworld"
    out_base.mkdir(parents=True, exist_ok=True)
    parquet_path = out_base / f"amlworld_{version}.parquet"
    norm.to_parquet(parquet_path, index=False)

    manifest = build_dataset_manifest(
        norm,
        dataset_name="amlworld",
        version=version,
        stage="processed",
        artifact_path=parquet_path,
        timestamp_column="event_ts",
        label_column="ground_truth_label",
        extra={"raw_file": raw_path.name, "raw_sha256": raw_checksum},
    )
    m_base = Path(manifest_dir) if manifest_dir else AI_ROOT / "data" / "manifests"
    write_dataset_manifest(manifest, m_base / f"amlworld_{version}.manifest.json")
    return norm, manifest, report
