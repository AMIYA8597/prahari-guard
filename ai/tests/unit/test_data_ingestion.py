"""Unit tests for Milestone 2: AMLworld, PaySim, and ScamWorld data ingestion & validation."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from ai.data_ingestion.amlworld_loader import ingest_amlworld_csv
from ai.data_ingestion.dataset_validation import validate_dataset
from ai.data_ingestion.manifests import load_dataset_manifest, verify_manifest_checksum
from ai.data_ingestion.paysim_loader import ingest_paysim_csv
from ai.data_ingestion.scamworld_loader import ingest_scamworld_parquet
from ai.reproducibility import sha256_file


def test_amlworld_ingestion_preserves_raw_and_validates(tmp_path: Path) -> None:
    raw = tmp_path / "aml_sample.csv"
    raw.write_text(
        "Timestamp,From Bank,Account,To Bank,Account.1,Amount Received,"
        "Receiving Currency,Amount Paid,Payment Currency,Payment Format,Is Laundering\n"
        "2026/01/05 10:00,001,A100,002,B200,1500.50,US Dollar,1500.50,US Dollar,ACH,0\n"
        "2026/01/05 10:15,002,B200,003,C300,1450.00,US Dollar,1450.00,US Dollar,Wire,1\n",
        encoding="utf-8",
    )
    orig_hash = sha256_file(raw)

    df, manifest, report = ingest_amlworld_csv(
        raw,
        version="test-aml-v1",
        output_dir=tmp_path / "out",
        manifest_dir=tmp_path / "manifests",
    )
    assert report.passed is True
    assert len(df) == 2
    assert sha256_file(raw) == orig_hash  # Raw untouched
    assert df["payer_account_ref"].iloc[0].startswith("AML_ACC_")
    assert manifest.class_distribution == {"0": 1, "1": 1}
    loaded_manifest = load_dataset_manifest(tmp_path / "manifests" / "amlworld_test-aml-v1.manifest.json")
    assert verify_manifest_checksum(loaded_manifest, tmp_path / "out" / "amlworld_test-aml-v1.parquet")


def test_paysim_ingestion_flags_non_app_scam_and_validates(tmp_path: Path) -> None:
    raw = tmp_path / "paysim_sample.csv"
    raw.write_text(
        "step,type,amount,nameOrig,oldbalanceOrg,newbalanceOrig,nameDest,oldbalanceDest,newbalanceDest,isFraud,isFlaggedFraud\n"
        "1,PAYMENT,9839.64,C1231006815,170136.0,160296.36,M1979787155,0.0,0.0,0,0\n"
        "2,TRANSFER,181000.00,C1305486145,181000.0,0.0,C553264065,0.0,0.0,1,0\n",
        encoding="utf-8",
    )

    df, manifest, report = ingest_paysim_csv(
        raw,
        version="test-ps-v1",
        output_dir=tmp_path / "out",
        manifest_dir=tmp_path / "manifests",
    )
    assert report.passed is True
    assert bool(df["is_app_scam_label"].any()) is False
    assert manifest.extra["is_app_scam_label_supported"] is False


def test_scamworld_loader_and_duplicate_or_negative_amount_rejection(tmp_path: Path) -> None:
    good = pd.DataFrame(
        {
            "txn_id": ["TXN_1", "TXN_2"],
            "event_ts": pd.to_datetime(["2026-11-01T10:00:00Z", "2026-11-01T10:05:00Z"], utc=True),
            "payer_account_ref": ["PRBA_ACC_1", "PRBA_ACC_2"],
            "payee_account_ref": ["PRBB_ACC_1", "PRBC_ACC_1"],
            "payer_institution": ["PRBA", "PRBA"],
            "payee_institution": ["PRBB", "PRBC"],
            "amount_paise": [50000, 120000],
            "currency": ["INR", "INR"],
            "rail": ["UPI", "IMPS"],
            "channel": ["MOBILE_APP", "MOBILE_APP"],
            "ground_truth_label": ["LEGITIMATE", "HARD_NEGATIVE"],
            "observed_label": ["UNREPORTED", "UNREPORTED"],
        }
    )
    p = tmp_path / "sw.parquet"
    good.to_parquet(p, index=False)
    _, manifest, report = ingest_scamworld_parquet(
        p, version="test-sw-v1", manifest_dir=tmp_path / "manifests"
    )
    assert report.passed is True
    assert manifest.generator_version == "scamworld-v1.0.0"

    bad = pd.concat([good, good.iloc[[0]]], ignore_index=True)
    bad.loc[2, "amount_paise"] = -100
    bad_report = validate_dataset(
        bad,
        dataset_name="scamworld",
        version="bad",
        required_columns=tuple(good.columns),
        id_column="txn_id",
        amount_column="amount_paise",
        timestamp_column="event_ts",
        currency_column="currency",
        allowed_currencies=("INR",),
    )
    assert bad_report.passed is False
    assert bad_report.duplicate_txn_ids == 1
    assert bad_report.invalid_amounts == 1

    with pytest.raises(FileNotFoundError):
        ingest_amlworld_csv(tmp_path / "does_not_exist.csv")
