"""CLI script to train, calibrate, explain, and export the LightGBM payer APP risk model."""

from __future__ import annotations

import json

from ai.models.payer.train import run_payer_training_pipeline
from ai.reproducibility import AI_ROOT


def main() -> int:
    res = run_payer_training_pipeline()
    out_report = AI_ROOT / "artifacts" / "reports" / "payer_baseline_ladder.json"
    out_report.parent.mkdir(parents=True, exist_ok=True)
    out_report.write_text(
        json.dumps(
            {
                "model_version": res.manifest.model_version,
                "dataset_version": res.manifest.dataset_version,
                "onnx_max_abs_diff": res.onnx_max_abs_diff,
                "baseline_ladder": res.baseline_ladder,
                "calibration": (
                    res.manifest.calibration.model_dump(mode="json") if res.manifest.calibration else None
                ),
                "thresholds": [t.model_dump(mode="json") for t in res.manifest.thresholds],
                "leakage_checks_passed": res.manifest.leakage_checks_passed,
                "leakage_report": res.manifest.leakage_report,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    for stage, m in res.baseline_ladder.items():
        print(
            f"{stage}: PR-AUC={m['pr_auc']:.4f} ROC-AUC={m['roc_auc']:.4f} "
            f"Recall@2%={m['recall_at_2pct_budget']:.4f} FP/1k={m['fp_per_1k_legit']:.2f} "
            f"Brier={m['brier_score']:.4f}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
