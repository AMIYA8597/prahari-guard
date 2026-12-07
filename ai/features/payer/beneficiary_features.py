"""Payer-to-beneficiary relationship and cached beneficiary-risk features."""

from __future__ import annotations

from datetime import datetime
from typing import Any


def compute_beneficiary_features(
    *,
    prior_payment_count: int,
    prior_total_paise: int,
    first_seen_at: datetime | None,
    whitelisted_effective: bool,
    payee_opened_at: datetime | None,
    payee_account_type_class: str,
    payee_verified_merchant: bool,
    payee_local_mule_score: float | None,
    payee_mule_computed_at: datetime | None,
    payee_consortium_level: str | None,
    payee_mobile_risk_level: str | None,
    payee_revoked_mobile: bool,
    now: datetime,
) -> dict[str, Any]:
    """Compute beneficiary relationship & freshness features strictly prior to `now`."""
    is_first = prior_payment_count == 0
    time_since_added_h = (
        max(0.0, (now - first_seen_at).total_seconds() / 3600.0)
        if first_seen_at is not None and first_seen_at <= now
        else 0.0
    )
    payee_age_days = (
        max(0, (now - payee_opened_at).days)
        if payee_opened_at is not None and payee_opened_at <= now
        else None
    )
    freshness_h = (
        max(0.0, (now - payee_mule_computed_at).total_seconds() / 3600.0)
        if (
            payee_local_mule_score is not None
            and payee_mule_computed_at is not None
            and payee_mule_computed_at <= now
        )
        else None
    )
    return {
        "first_time_payee": is_first,
        "payee_payment_count": int(prior_payment_count),
        "payee_total_paise": int(prior_total_paise),
        "payee_whitelisted_effective": bool(whitelisted_effective),
        "payee_account_age_days": payee_age_days,
        "payee_age_missing": payee_age_days is None,
        "payee_account_type_class": payee_account_type_class or "UNKNOWN",
        "payee_verified_merchant": bool(payee_verified_merchant),
        "time_since_payee_added_hours": time_since_added_h,
        "payee_hist_frequency_30d": float(prior_payment_count) / 30.0,
        "payee_local_mule_score": payee_local_mule_score,
        "payee_risk_missing": payee_local_mule_score is None,
        "beneficiary_risk_freshness_hours": freshness_h,
        "payee_consortium_level": payee_consortium_level,
        "payee_mobile_risk_level": payee_mobile_risk_level,
        "payee_revoked_mobile": bool(payee_revoked_mobile),
    }
