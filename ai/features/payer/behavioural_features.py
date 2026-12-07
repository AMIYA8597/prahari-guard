"""Payer behavioural deviation and authorised contextual telemetry features."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import numpy as np


def compute_behavioural_features(
    *,
    hour_ist: int,
    prior_hours_ist: Sequence[int],
    out_count_24h: int,
    out_count_7d: int,
    new_payees_7d: int,
    liquidity_event_72h: bool,
    session_on_active_call: bool,
    session_call_duration_seconds: int,
    session_screen_share_active: bool,
    session_remote_access_app: bool,
    session_new_device: bool,
    trusted_contact_active: bool,
    unusual_contact_context: bool,
) -> dict[str, Any]:
    """Compute behavioural deviation metrics and explicit authorised/simulated session signals."""
    freq_dev = float(out_count_24h) / max(float(out_count_7d) / 7.0, 0.2)
    new_payee_rate = float(new_payees_7d) / max(float(out_count_7d), 1.0)
    if len(prior_hours_ist) >= 3:
        mean_h = float(np.mean(prior_hours_ist))
        diff = abs(float(hour_ist) - mean_h)
        tod_dev = min(diff, 24.0 - diff)
    else:
        tod_dev = 0.0

    return {
        "freq_deviation_ratio": freq_dev,
        "time_of_day_deviation": tod_dev,
        "new_payee_rate_7d": new_payee_rate,
        "liquidity_event_72h": bool(liquidity_event_72h),
        "session_on_active_call": bool(session_on_active_call),
        "session_call_duration_seconds": int(session_call_duration_seconds),
        "session_screen_share_active": bool(session_screen_share_active),
        "session_remote_access_app": bool(session_remote_access_app),
        "session_new_device": bool(session_new_device),
        "trusted_contact_active": bool(trusted_contact_active),
        "unusual_contact_context": bool(unusual_contact_context),
    }
