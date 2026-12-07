"""Confidence & missing-signal status helpers for risk fusion."""

from __future__ import annotations

from typing import Literal

from ai.schemas.feature_schema import SignalAvailability


def compute_confidence_status(
    payer_status: SignalAvailability,
    beneficiary_status: SignalAvailability,
) -> tuple[Literal["HIGH", "MEDIUM", "DEGRADED"], list[str], list[str]]:
    """Derive overall fusion confidence, contributing signals, and missing/degraded signals."""
    contributing: list[str] = []
    missing: list[str] = []

    if payer_status == "AVAILABLE":
        contributing.append("payer_app_model")
    else:
        missing.append(f"payer:{payer_status}")

    if beneficiary_status == "AVAILABLE":
        contributing.append("beneficiary_mule_snapshot")
    else:
        missing.append(f"beneficiary:{beneficiary_status}")

    if payer_status in ("UNAVAILABLE", "INVALID") or beneficiary_status == "INVALID":
        confidence: Literal["HIGH", "MEDIUM", "DEGRADED"] = "DEGRADED"
    elif payer_status in ("STALE", "FALLBACK_USED") or beneficiary_status in (
        "STALE",
        "UNAVAILABLE",
        "FALLBACK_USED",
    ):
        confidence = "MEDIUM"
    else:
        confidence = "HIGH"
    return confidence, contributing, missing
