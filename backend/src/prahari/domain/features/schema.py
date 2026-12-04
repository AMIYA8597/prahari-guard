"""Versioned online feature schema (fs-1) shared across feature stores, scoring, and audit snapshots."""

from __future__ import annotations

from dataclasses import asdict, dataclass, fields
from typing import Final

FEATURE_SCHEMA_VERSION: Final[str] = "fs-1"


@dataclass(frozen=True, slots=True)
class FeatureSchemaFs1:
    """Canonical real-time scoring feature snapshot (`fs-1`).

    Floats are used strictly for statistical ratios and z-scores; all monetary
    totals are integer paise (`int`).
    """

    # Payer sliding-window & long-horizon stats
    out_count_1h: int | None = None
    out_sum_1h_paise: int | None = None
    out_count_24h: int | None = None
    out_sum_24h_paise: int | None = None
    out_count_7d: int | None = None
    out_sum_7d_paise: int | None = None
    new_payees_7d: int | None = None
    payer_amount_stats_n: int | None = None
    payer_amount_mean_log: float | None = None
    payer_amount_m2_log: float | None = None
    payer_median_daily_outflow_30d_paise: int | None = None
    liquidity_event_72h: bool | None = None

    # Payee edge & relationship state
    first_time_payee: bool | None = None
    payee_payment_count: int | None = None
    payee_total_paise: int | None = None
    payee_whitelisted_effective: bool | None = None

    # Payee risk signals & account attributes
    payee_local_mule_score: float | None = None
    payee_consortium_level: str | None = None
    payee_mobile_risk_level: str | None = None
    payee_revoked_mobile: bool | None = None
    payee_account_age_days: int | None = None
    payee_account_type_class: str | None = None
    payee_verified_merchant: bool | None = None

    def to_dict(self) -> dict[str, int | float | bool | str | None]:
        """Serialize to JSON-compatible dictionary preserving every schema field."""
        return asdict(self)


FEATURE_SCHEMA_FIELDS: Final[tuple[str, ...]] = tuple(f.name for f in fields(FeatureSchemaFs1))


@dataclass(frozen=True, slots=True)
class MuleFeatureVector:
    """Account-level mule monitoring feature vector persisted to `mule_features`."""

    account_age_days: int
    credits_24h_count: int
    credits_24h_paise: int
    distinct_payers_24h: int
    distinct_payer_banks_24h: int
    pass_through_ratio_1h: float | None
    median_dwell_minutes: float | None
    credits_30d_paise: int
    declared_ratio_30d: float | None
    dormant_reactivated: bool
    new_device_before_burst: bool
