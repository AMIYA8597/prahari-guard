"""Canonical AI feature metadata & schema contracts anchored to Part 1's fs-1."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from prahari.domain.features.schema import (
    FEATURE_SCHEMA_FIELDS,
    FEATURE_SCHEMA_VERSION,
    FeatureSchemaFs1,
    MuleFeatureVector,
)

SignalAvailability = Literal["AVAILABLE", "STALE", "UNAVAILABLE", "INVALID", "FALLBACK_USED"]


class FeatureDefinition(BaseModel):
    """Registry metadata entry for a single engineered feature."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    description: str
    dtype: str
    source: str
    calculation: str
    lookback_window: str
    availability_rule: str
    missing_behaviour: str
    leakage_risk: str
    version: str
    model_usage: tuple[str, ...]
    monotonic_direction: int = 0


class PayerFeatureRow(BaseModel):
    """Validated payer feature row combining Part 1 fs-1 core and extended v2 features."""

    model_config = ConfigDict(extra="forbid")

    # Event metadata (never passed as model input features)
    txn_id: str
    payer_account_ref: str
    payee_ref: str
    event_ts: str
    feature_schema_version: str = Field(default="fs-2")

    # Core fs-1 fields
    out_count_1h: int = 0
    out_sum_1h_paise: int = 0
    out_count_24h: int = 0
    out_sum_24h_paise: int = 0
    out_count_7d: int = 0
    out_sum_7d_paise: int = 0
    new_payees_7d: int = 0
    payer_amount_stats_n: int = 0
    payer_amount_mean_log: float | None = None
    payer_amount_m2_log: float | None = None
    payer_median_daily_outflow_30d_paise: int | None = None
    liquidity_event_72h: bool = False

    first_time_payee: bool = True
    payee_payment_count: int = 0
    payee_total_paise: int = 0
    payee_whitelisted_effective: bool = False

    payee_local_mule_score: float | None = None
    payee_consortium_level: str | None = None
    payee_mobile_risk_level: str | None = None
    payee_revoked_mobile: bool = False
    payee_account_age_days: int | None = None
    payee_account_type_class: str = "UNKNOWN"
    payee_verified_merchant: bool = False

    # Extended fs-2 transaction, behavioural & session features
    amount_paise: int
    log1p_amount_inr: float
    amount_z_score: float | None = None
    amount_percentile_30d: float | None = None
    amount_to_hist_median_ratio: float | None = None
    amount_to_30d_daily_median_ratio: float | None = None
    amount_to_declared_profile_ratio: float | None = None
    time_since_prev_txn_seconds: float | None = None
    hour_ist: int = Field(ge=0, le=23)
    is_night_ist: bool = False
    is_weekend_ist: bool = False
    in_count_24h: int = 0
    in_sum_24h_paise: int = 0
    failed_count_24h: int = 0
    payment_acceleration_1h_vs_24h: float = 0.0
    freq_deviation_ratio: float | None = None
    time_of_day_deviation: float | None = None
    new_payee_rate_7d: float = 0.0
    payee_hist_frequency_30d: float = 0.0
    time_since_payee_added_hours: float | None = None
    beneficiary_risk_freshness_hours: float | None = None
    session_on_active_call: bool = False
    session_call_duration_seconds: int = 0
    session_screen_share_active: bool = False
    session_remote_access_app: bool = False
    session_new_device: bool = False
    trusted_contact_active: bool = False
    unusual_contact_context: bool = False


__all__ = [
    "FEATURE_SCHEMA_FIELDS",
    "FEATURE_SCHEMA_VERSION",
    "FeatureDefinition",
    "FeatureSchemaFs1",
    "MuleFeatureVector",
    "PayerFeatureRow",
    "SignalAvailability",
]
