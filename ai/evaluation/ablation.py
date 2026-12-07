"""Full A0..A8 ablation ladder orchestrator (Section 14.6)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ai.models.mule.hybrid import run_hybrid_mule_pipeline
from ai.models.payer.train import run_payer_training_pipeline
from ai.reproducibility import AI_ROOT


def run_full_ablation_ladder(
    *,
    dataset_seed: int = 42,
    output_path: str | Path | None = None,
) -> dict[str, Any]:
    """Execute A0..A8 benchmark ladder and persist verifiable metrics JSON."""
    payer_res = run_payer_training_pipeline(dataset_seed=dataset_seed, log_mlflow=True)
    hybrid_res = run_hybrid_mule_pipeline(dataset_seed=dataset_seed, log_mlflow=True)

    # A7: Hybrid payer + mule fusion summary, A8: + simulated consortium boost
    a7_score = {
        "payer_pr_auc": payer_res.baseline_ladder["A2c_lightgbm_calibrated"]["pr_auc"],
        "mule_best_pr_auc": hybrid_res.ablations[hybrid_res.best_model_name]["raw_pr_auc"],
        "mule_best_variant": hybrid_res.best_model_name,
    }
    report = {
        "dataset_seed": dataset_seed,
        "A0_to_A2_payer_ladder": payer_res.baseline_ladder,
        "A3_to_A6_mule_hybrid_ladder": hybrid_res.ablations,
        "graph_encoder_comparison": hybrid_res.graph_benchmarks,
        "A7_hybrid_summary": a7_score,
        "A8_consortium_note": (
            "Consortium signals (SUSPECT/CONFIRMED_MULE/CLEARED/REVOKED) are evaluated in "
            "ai/fusion/evaluation.py and Part 1 tests/e2e/test_scenarios.py."
        ),
    }

    out = Path(output_path) if output_path else AI_ROOT / "artifacts" / "reports" / "ablation_ladder.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report
