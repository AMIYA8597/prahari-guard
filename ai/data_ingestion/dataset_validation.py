"""Formal data quality validation for financial transaction datasets."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pandas as pd

from ai.schemas.dataset_schema import (
    ColumnSchemaEntry,
    DataQualityCheckResult,
    DatasetValidationReport,
)


def inspect_dataframe_schema(df: pd.DataFrame) -> list[ColumnSchemaEntry]:
    """Inspect dataframe columns, dtypes, nullability, and null counts."""
    entries: list[ColumnSchemaEntry] = []
    for col in df.columns:
        nulls = int(df[col].isna().sum())
        entries.append(
            ColumnSchemaEntry(
                name=str(col),
                dtype=str(df[col].dtype),
                nullable=nulls > 0,
                null_count=nulls,
            )
        )
    return entries


def validate_dataset(
    df: pd.DataFrame,
    *,
    dataset_name: str,
    version: str,
    required_columns: tuple[str, ...],
    id_column: str,
    amount_column: str,
    timestamp_column: str,
    currency_column: str | None = None,
    allowed_currencies: tuple[str, ...] = ("INR", "USD", "EUR"),
    entity_columns: tuple[str, ...] = (),
    label_column: str | None = None,
    allowed_labels: tuple[Any, ...] | None = None,
    min_year: int = 2000,
    max_year: int = 2035,
) -> DatasetValidationReport:
    """Run formal schema, duplicate, amount, timestamp, currency, entity, and label checks."""
    checks: list[DataQualityCheckResult] = []
    missing_cols = [c for c in required_columns if c not in df.columns]
    checks.append(
        DataQualityCheckResult(
            check_name="required_columns",
            passed=len(missing_cols) == 0,
            details="all present" if not missing_cols else f"missing={missing_cols}",
        )
    )
    if missing_cols:
        return DatasetValidationReport(
            dataset_name=dataset_name,
            version=version,
            passed=False,
            row_count=len(df),
            checks=checks,
            validated_at=datetime.now(UTC),
        )

    dup_ids = int(df[id_column].duplicated().sum()) if len(df) > 0 else 0
    checks.append(
        DataQualityCheckResult(
            check_name="unique_txn_ids",
            passed=dup_ids == 0,
            details=f"duplicate_txn_ids={dup_ids}",
        )
    )

    amounts = pd.to_numeric(df[amount_column], errors="coerce")
    invalid_amounts = int((amounts.isna() | (amounts <= 0)).sum())
    checks.append(
        DataQualityCheckResult(
            check_name="positive_finite_amounts",
            passed=invalid_amounts == 0,
            details=f"invalid_amounts={invalid_amounts}",
        )
    )

    ts = pd.to_datetime(df[timestamp_column], utc=True, errors="coerce")
    invalid_ts = int((ts.isna() | (ts.dt.year < min_year) | (ts.dt.year > max_year)).sum())
    checks.append(
        DataQualityCheckResult(
            check_name="valid_utc_timestamps",
            passed=invalid_ts == 0,
            details=f"invalid_timestamps={invalid_ts}",
        )
    )

    invalid_currencies = 0
    if currency_column is not None and currency_column in df.columns:
        curr = df[currency_column].astype(str).str.upper()
        invalid_currencies = int((~curr.isin(allowed_currencies)).sum())
        checks.append(
            DataQualityCheckResult(
                check_name="consistent_currencies",
                passed=invalid_currencies == 0,
                details=f"invalid_currencies={invalid_currencies}",
            )
        )

    missing_entities = 0
    for ecol in entity_columns:
        if ecol in df.columns:
            missing_entities += int((df[ecol].isna() | (df[ecol].astype(str).str.strip() == "")).sum())
    checks.append(
        DataQualityCheckResult(
            check_name="non_empty_entity_refs",
            passed=missing_entities == 0,
            details=f"missing_entity_refs={missing_entities}",
        )
    )

    if label_column is not None and label_column in df.columns and allowed_labels is not None:
        bad_labels = int((~df[label_column].isin(allowed_labels)).sum())
        checks.append(
            DataQualityCheckResult(
                check_name="valid_labels",
                passed=bad_labels == 0,
                details=f"invalid_labels={bad_labels}",
            )
        )

    all_passed = all(c.passed for c in checks)
    return DatasetValidationReport(
        dataset_name=dataset_name,
        version=version,
        passed=all_passed,
        row_count=len(df),
        duplicate_txn_ids=dup_ids,
        invalid_amounts=invalid_amounts,
        invalid_timestamps=invalid_ts,
        invalid_currencies=invalid_currencies,
        missing_entity_refs=missing_entities,
        checks=checks,
        validated_at=datetime.now(UTC),
    )
