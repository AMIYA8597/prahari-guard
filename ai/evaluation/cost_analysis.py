"""Customer harm and synthetic financial cost analysis."""

from __future__ import annotations

from typing import Any

import numpy as np


def compute_cost_weighted_summary(
    y_true: np.ndarray,
    y_score: np.ndarray,
    amounts_paise: np.ndarray,
    *,
    threshold: float,
    fp_friction_cost_inr: float = 250.0,
) -> dict[str, Any]:
    """Compute synthetic rupees intercepted vs customer-friction cost."""
    yt = np.asarray(y_true, dtype=int)
    ys = np.asarray(y_score, dtype=float)
    amts_inr = np.asarray(amounts_paise, dtype=np.float64) / 100.0
    preds = (ys >= threshold).astype(int)

    tp_inr = float(np.sum(amts_inr[(yt == 1) & (preds == 1)]))
    fn_inr = float(np.sum(amts_inr[(yt == 1) & (preds == 0)]))
    fp_count = int(np.sum((yt == 0) & (preds == 1)))
    fp_friction_inr = float(fp_count * fp_friction_cost_inr)

    return {
        "threshold": float(threshold),
        "synthetic_scam_inr_intercepted": tp_inr,
        "synthetic_scam_inr_missed": fn_inr,
        "synthetic_fp_interventions": fp_count,
        "synthetic_friction_cost_inr": fp_friction_inr,
        "synthetic_net_utility_inr": tp_inr - fp_friction_inr,
        "disclaimer": "Synthetic scenario estimate only; not real bank savings.",
    }
