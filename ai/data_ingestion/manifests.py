"""Dataset manifest creation, serialization, and checksum verification."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import pandas as pd

from ai.data_ingestion.dataset_validation import inspect_dataframe_schema
from ai.data_ingestion.provenance import PROVENANCE_REGISTRY
from ai.reproducibility import sha256_file
from ai.schemas.dataset_schema import DatasetManifest


def build_dataset_manifest(
    df: pd.DataFrame,
    *,
    dataset_name: str,
    version: str,
    stage: Literal["raw", "interim", "processed", "synthetic"],
    artifact_path: str | Path,
    timestamp_column: str,
    label_column: str,
    transformation_version: str = "ingest-v1.0.0",
    generator_version: str | None = None,
    source_override: str | None = None,
    extra: dict[str, Any] | None = None,
) -> DatasetManifest:
    """Construct a checksummed DatasetManifest from a validated DataFrame and saved file."""
    prov = PROVENANCE_REGISTRY[dataset_name]
    ts = pd.to_datetime(df[timestamp_column], utc=True, errors="coerce").dropna()
    ts_start = ts.min().to_pydatetime() if len(ts) > 0 else None
    ts_end = ts.max().to_pydatetime() if len(ts) > 0 else None

    vc = (
        df[label_column].astype(str).value_counts(dropna=False).to_dict()
        if label_column in df.columns
        else {}
    )
    class_dist = {str(k): int(v) for k, v in vc.items()}

    return DatasetManifest(
        dataset_name=dataset_name,
        version=version,
        stage=stage,
        source=source_override or prov.default_source,
        licence=prov.licence,
        download_or_generated_at=datetime.now(UTC),
        checksum_sha256=sha256_file(artifact_path),
        row_count=len(df),
        column_schema=inspect_dataframe_schema(df),
        label_definition=prov.label_definition,
        time_range_start=ts_start,
        time_range_end=ts_end,
        transformation_version=transformation_version,
        generator_version=generator_version,
        class_distribution=class_dist,
        limitations=list(prov.limitations),
        extra=extra or {},
    )


def write_dataset_manifest(manifest: DatasetManifest, path: str | Path) -> Path:
    """Persist DatasetManifest JSON cleanly with deterministic formatting."""
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
    return out


def load_dataset_manifest(path: str | Path) -> DatasetManifest:
    """Load and validate a DatasetManifest JSON file."""
    return DatasetManifest.model_validate_json(Path(path).read_text(encoding="utf-8"))


def verify_manifest_checksum(manifest: DatasetManifest, data_path: str | Path) -> bool:
    """Verify that the artifact on disk matches the manifest SHA-256 checksum."""
    return sha256_file(data_path) == manifest.checksum_sha256
