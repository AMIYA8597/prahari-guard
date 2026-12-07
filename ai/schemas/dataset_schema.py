"""Dataset provenance, validation report, and manifest schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class ColumnSchemaEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    dtype: str
    nullable: bool = True
    null_count: int = 0


class DatasetManifest(BaseModel):
    """Immutable provenance manifest emitted for every raw or processed dataset."""

    model_config = ConfigDict(extra="forbid")

    dataset_name: str
    version: str
    stage: Literal["raw", "interim", "processed", "synthetic"]
    source: str
    licence: str
    download_or_generated_at: datetime
    checksum_sha256: str
    row_count: int = Field(ge=0)
    column_schema: list[ColumnSchemaEntry]
    label_definition: str
    time_range_start: datetime | None = None
    time_range_end: datetime | None = None
    transformation_version: str
    generator_version: str | None = None
    class_distribution: dict[str, int] = Field(default_factory=dict)
    limitations: list[str] = Field(default_factory=list)
    extra: dict[str, Any] = Field(default_factory=dict)


class DataQualityCheckResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    check_name: str
    passed: bool
    details: str


class DatasetValidationReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset_name: str
    version: str
    passed: bool
    row_count: int
    duplicate_txn_ids: int = 0
    invalid_amounts: int = 0
    invalid_timestamps: int = 0
    invalid_currencies: int = 0
    missing_entity_refs: int = 0
    checks: list[DataQualityCheckResult] = Field(default_factory=list)
    validated_at: datetime
