"""CLI script to train GraphSAGE, GAT, and run the A3..A6 hybrid mule ablation ladder."""

from __future__ import annotations

import json

from ai.models.mule.hybrid import run_hybrid_mule_pipeline
from ai.reproducibility import AI_ROOT


def main() -> int:
    res = run_hybrid_mule_pipeline()
    out = AI_ROOT / "artifacts" / "reports" / "graph_and_hybrid_ablation.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(
            {
                "best_model": res.best_model_name,
                "selection_split": "val",
                "leakage_checks_passed": res.best_manifest.leakage_checks_passed,
                "leakage_report": res.best_manifest.leakage_report,
                "ablations": res.ablations,
                "graph_benchmarks": res.graph_benchmarks,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print("Graph Benchmarks:", json.dumps(res.graph_benchmarks, indent=2))
    print("Hybrid Ablations:", json.dumps(res.ablations, indent=2))
    print(f"Selected best mule variant: {res.best_model_name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
