"""CLI script to train and evaluate the tabular mule XGBoost baseline."""

from __future__ import annotations

import json

from ai.models.mule.train import run_mule_tabular_training_pipeline
from ai.reproducibility import AI_ROOT


def main() -> int:
    res = run_mule_tabular_training_pipeline()
    out = AI_ROOT / "artifacts" / "reports" / "mule_tabular_baseline.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res.baseline_ladder, indent=2), encoding="utf-8")
    for stage, m in res.baseline_ladder.items():
        print(
            f"{stage}: PR-AUC={m['pr_auc']:.4f} Recall@5%={m['recall_at_5pct_budget']:.4f} "
            f"HardNegFPR={m.get('hard_negative_fpr', 0.0):.4f}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
