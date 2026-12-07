"""Payer amount deviation features reusing Part 1 Welford & amount_z."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import numpy as np

from prahari.domain.features.streaming import Welford, amount_z


def compute_amount_features(
    *,
    amount_paise: int,
    welford: Welford,
    prior_30d_amounts_paise: Sequence[int],
    daily_median_30d_paise: int | None,
    declared_monthly_credit_paise: int | None,
) -> dict[str, Any]:
    """Compute Welford z-score, historical percentile, and profile/median ratios."""
    z_score = amount_z(welford, amount_paise)
    if prior_30d_amounts_paise:
        arr = np.asarray(prior_30d_amounts_paise, dtype=np.float64)
        pct = float(np.mean(arr <= float(amount_paise)))
        hist_med = float(np.median(arr))
        hist_ratio = float(amount_paise) / max(hist_med, 100.0)
    else:
        pct = 0.5
        hist_ratio = 1.0

    daily_ratio = (
        float(amount_paise) / max(float(daily_median_30d_paise), 100.0)
        if daily_median_30d_paise is not None and daily_median_30d_paise > 0
        else 1.0
    )
    declared_ratio = (
        float(amount_paise) / max(float(declared_monthly_credit_paise), 100.0)
        if declared_monthly_credit_paise is not None and declared_monthly_credit_paise > 0
        else 0.0
    )
    return {
        "amount_z_score": z_score,
        "amount_z_missing": z_score is None,
        "amount_percentile_30d": pct,
        "amount_to_hist_median_ratio": hist_ratio,
        "amount_to_30d_daily_median_ratio": daily_ratio,
        "amount_to_declared_profile_ratio": declared_ratio,
        "payer_amount_stats_n": welford.n,
        "payer_amount_mean_log": welford.mean if welford.n > 0 else None,
        "payer_amount_m2_log": welford.m2 if welford.n > 0 else None,
        "payer_median_daily_outflow_30d_paise": daily_median_30d_paise,
    }
