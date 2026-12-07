"""CLI script to validate and manifest AMLworld, PaySim, or ScamWorld datasets."""

from __future__ import annotations

import argparse
from pathlib import Path

from ai.data_ingestion.amlworld_loader import ingest_amlworld_csv
from ai.data_ingestion.paysim_loader import ingest_paysim_csv
from ai.data_ingestion.scamworld_loader import ingest_scamworld_parquet


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate and manifest PRAHARI datasets.")
    parser.add_argument("--dataset", choices=["amlworld", "paysim", "scamworld"], required=True)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--version", default="v1")
    args = parser.parse_args()

    if args.dataset == "amlworld":
        _, manifest, report = ingest_amlworld_csv(args.input, version=args.version)
    elif args.dataset == "paysim":
        _, manifest, report = ingest_paysim_csv(args.input, version=args.version)
    else:
        _, manifest, report = ingest_scamworld_parquet(args.input, version=args.version)

    print(
        f"Dataset={manifest.dataset_name} version={manifest.version} "
        f"rows={manifest.row_count} passed={report.passed}"
    )
    print(f"Checksum={manifest.checksum_sha256}")
    return 0 if report.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
