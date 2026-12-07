"""Event-time payer velocity features matching Part 1 compute_velocity_window semantics."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any

from prahari.domain.features.streaming import VelocityAttempt, compute_velocity_window


def compute_velocity_features(
    *,
    prior_attempts: Sequence[VelocityAttempt],
    prior_incoming_24h_paise: Sequence[int],
    failed_count_24h: int,
    now: datetime,
) -> dict[str, Any]:
    """Compute 1h, 24h, 7d velocity windows strictly prior to `now`."""
    now_ms = int(now.timestamp() * 1000)
    # Exclude any attempt at or after now_ms if caller included future items
    strict_prior = [a for a in prior_attempts if a.at_ms < now_ms]
    vel = compute_velocity_window(strict_prior, now_ms=now_ms)
    accel = float(vel.out_count_1h) / max(float(vel.out_count_24h) / 24.0, 0.1)
    return {
        "out_count_1h": vel.out_count_1h,
        "out_sum_1h_paise": vel.out_sum_1h_paise,
        "out_count_24h": vel.out_count_24h,
        "out_sum_24h_paise": vel.out_sum_24h_paise,
        "out_count_7d": vel.out_count_7d,
        "out_sum_7d_paise": vel.out_sum_7d_paise,
        "new_payees_7d": vel.new_payees_7d,
        "in_count_24h": len(prior_incoming_24h_paise),
        "in_sum_24h_paise": int(sum(prior_incoming_24h_paise)),
        "failed_count_24h": int(failed_count_24h),
        "payment_acceleration_1h_vs_24h": accel,
    }


def prune_window_cutoff(now: datetime, hours: int) -> datetime:
    """Return closed-window start timestamp."""
    return now - timedelta(hours=hours)
