"""CLI utility to materialize ScamWorld synthetic datasets and show public archive provenance instructions."""

from __future__ import annotations

import argparse
import json

from ai.config_loader import ensure_ai_directories
from ai.simulation.scamworld.generator import ScamWorldConfig, generate_scamworld_dataset


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Materialize reproducible ScamWorld datasets and check raw public dataset slots."
    )
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--preset", type=str, default="baseline")
    parser.add_argument("--num-days", type=int, default=24)
    args = parser.parse_args()

    dirs = ensure_ai_directories()
    ds = generate_scamworld_dataset(
        ScamWorldConfig(seed=args.seed, drift_preset=args.preset, num_days=args.num_days),
        persist=True,
    )
    summary = {
        "scamworld_manifest": ds.manifest.model_dump(mode="json") if ds.manifest else None,
        "raw_public_archives_dir": str(dirs["raw"]),
        "public_dataset_note": (
            "Place verified AMLworld/PaySim CSVs in ai/data/raw/ and validate via "
            "`python -m ai.scripts.validate_datasets`. Never commit raw public data to git."
        ),
    }
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
