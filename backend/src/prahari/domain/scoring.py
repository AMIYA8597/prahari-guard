"""Pure baseline scoring models and payee risk fusion (S9.6, S9.7, S9.8)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from prahari.core.errors import ValidationError
from prahari.domain.features.schema import FeatureSchemaFs1, MuleFeatureVector
from prahari.domain.features.streaming import Welford, amount_z

RiskBand = Literal["LOW", "MEDIUM", "HIGH"]

DEFAULT_CONSORTIUM_PRIOR: dict[str, float] = {
    "CLEARED": 0.05,
    "WATCH": 0.40,
    "SUSPECT": 0.75,
    "CONFIRMED_MULE": 0.97,
}

DEFAULT_MOBILE_PRIOR: dict[str, float] = {
    "MEDIUM": 0.50,
    "HIGH": 0.75,
    "VERY_HIGH": 0.90,
}

_MAX_REASONS = 5


def sigmoid(z: float) -> float:
    """Compute numerically stable logistic sigmoid."""
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    exp_z = math.exp(z)
    return exp_z / (1.0 + exp_z)


def risk_band(score: float) -> RiskBand:
    """Map probability score in [0, 1] to display risk band."""
    if score >= 0.65:  # noqa: PLR2004
        return "HIGH"
    if score >= 0.35:  # noqa: PLR2004
        return "MEDIUM"
    return "LOW"


@dataclass(frozen=True, slots=True)
class SessionSignals:
    """Real-time device/call session attributes supplied on scoring requests."""

    new_device: bool = False
    on_active_call: bool = False
    call_duration_seconds: int = 0
    screen_share_active: bool = False
    remote_access_app_present: bool = False


@dataclass(frozen=True, slots=True)
class ModelScoreResult:
    """Output of evaluating a scoring model prior to policy evaluation."""

    score: float
    band: RiskBand
    model_label: str
    top_reasons: tuple[str, ...]
    fired_indicators: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class PayeeRiskFused:
    """Result of fusing local mule score, consortium tier, mobile tier, and revocation."""

    score: float
    band: RiskBand
    basis: str
    reasons: tuple[str, ...]
    consortium_level: str | None


class PayerRiskModel(Protocol):
    """Protocol implemented by Layer 1 BaselinePayerModel and Layer 2 ONNX/LightGBM adapters."""

    model_label: str

    def score(
        self,
        *,
        features: FeatureSchemaFs1,
        amount_paise: int,
        customer_age_years: int | None,
        hour_ist: int,
        session: SessionSignals,
    ) -> ModelScoreResult: ...


class MuleRiskModel(Protocol):
    """Protocol implemented by Layer 1 BaselineMuleModel and Layer 2 Hybrid Mule adapters."""

    model_label: str

    def score(self, mule: MuleFeatureVector) -> ModelScoreResult: ...


def _top_reasons_sorted(contributions: list[tuple[str, float]]) -> tuple[str, ...]:
    ordered = sorted(contributions, key=lambda pair: (-pair[1], pair[0]))
    return tuple(code for code, _ in ordered[:_MAX_REASONS])


class BaselinePayerModel:
    """Pure interpretable logistic-linear prior for payer APP scam risk (S9.6)."""

    def __init__(self, config: dict[str, Any]) -> None:
        self.name = str(config.get("name", "baseline_payer"))
        self.version = str(config.get("version", "1.0.0"))
        self.model_label = f"{self.name}@{self.version}"
        self.intercept = float(config["intercept"])
        raw_weights = config.get("weights", {})
        raw_thresholds = config.get("indicator_thresholds", {})
        if not isinstance(raw_weights, dict) or not isinstance(raw_thresholds, dict):
            msg = "Model weights and indicator_thresholds must be mappings"
            raise ValidationError(msg)
        self.weights: dict[str, float] = {str(k): float(v) for k, v in raw_weights.items()}
        self.thresholds: dict[str, int] = {str(k): int(v) for k, v in raw_thresholds.items()}

    def score(
        self,
        *,
        features: FeatureSchemaFs1,
        amount_paise: int,
        customer_age_years: int | None,
        hour_ist: int,
        session: SessionSignals,
    ) -> ModelScoreResult:
        """Compute payer scam score in [0, 1] and ordered reason codes (S9.6)."""
        welford = Welford(
            n=features.payer_amount_stats_n or 0,
            mean=features.payer_amount_mean_log or 0.0,
            m2=features.payer_amount_m2_log or 0.0,
        )
        z_amt = amount_z(welford, amount_paise)
        senior_age = self.thresholds.get("senior_age", 70)
        senior_paise = self.thresholds.get("senior_high_value_paise", 5_000_000)
        vel_1h_thresh = self.thresholds.get("high_velocity_1h_count", 4)
        new_payees_thresh = self.thresholds.get("many_new_payees_7d", 3)
        outflow_mult = self.thresholds.get("cumulative_outflow_24h_multiple", 5)

        median_30d = features.payer_median_daily_outflow_30d_paise
        cum_24h = (features.out_sum_24h_paise or 0) + amount_paise
        cum_outflow_high = median_30d is not None and median_30d > 0 and cum_24h >= outflow_mult * median_30d

        indicators: dict[str, tuple[bool, str]] = {
            "first_time_payee": (bool(features.first_time_payee), "FIRST_TIME_PAYEE"),
            "amount_z_ge_3": (z_amt is not None and z_amt >= 3.0, "AMOUNT_SPIKE"),  # noqa: PLR2004
            "liquidity_event_72h": (bool(features.liquidity_event_72h), "LIQUIDITY_EVENT_72H"),
            "on_active_call": (bool(session.on_active_call), "ON_ACTIVE_CALL"),
            "screen_share_active": (bool(session.screen_share_active), "SCREEN_SHARE_ACTIVE"),
            "remote_access_app": (bool(session.remote_access_app_present), "REMOTE_ACCESS_APP"),
            "new_device": (bool(session.new_device), "NEW_DEVICE"),
            "night_time": (hour_ist >= 23 or hour_ist < 5, "NIGHT_TIME"),  # noqa: PLR2004
            "senior_high_value": (
                customer_age_years is not None
                and customer_age_years >= senior_age
                and amount_paise >= senior_paise,
                "SENIOR_HIGH_VALUE",
            ),
            "high_velocity_1h": ((features.out_count_1h or 0) >= vel_1h_thresh, "HIGH_VELOCITY_1H"),
            "many_new_payees_7d": ((features.new_payees_7d or 0) >= new_payees_thresh, "MANY_NEW_PAYEES_7D"),
            "cumulative_outflow_24h_high": (cum_outflow_high, "CUMULATIVE_OUTFLOW_24H"),
        }

        z = self.intercept
        fired: list[str] = []
        contributions: list[tuple[str, float]] = []
        for ind_key, (active, reason_code) in indicators.items():
            if active:
                w = self.weights.get(ind_key, 0.0)
                z += w
                fired.append(ind_key)
                contributions.append((reason_code, w))

        prob = sigmoid(z)
        return ModelScoreResult(
            score=prob,
            band=risk_band(prob),
            model_label=self.model_label,
            top_reasons=_top_reasons_sorted(contributions),
            fired_indicators=tuple(fired),
        )


class BaselineMuleModel:
    """Pure interpretable logistic-linear prior for account mule risk (S9.7)."""

    def __init__(self, config: dict[str, Any]) -> None:
        self.name = str(config.get("name", "baseline_mule"))
        self.version = str(config.get("version", "1.0.0"))
        self.model_label = f"{self.name}@{self.version}"
        self.intercept = float(config["intercept"])
        raw_weights = config.get("weights", {})
        raw_thresholds = config.get("indicator_thresholds", {})
        if not isinstance(raw_weights, dict) or not isinstance(raw_thresholds, dict):
            msg = "Mule model weights and indicator_thresholds must be mappings"
            raise ValidationError(msg)
        self.weights: dict[str, float] = {str(k): float(v) for k, v in raw_weights.items()}
        self.thresholds: dict[str, float] = {str(k): float(v) for k, v in raw_thresholds.items()}

    def score(self, mule: MuleFeatureVector) -> ModelScoreResult:
        """Compute account mule score in [0, 1] and ordered reason codes (S9.7)."""
        young_days = int(self.thresholds.get("account_young_days", 30))
        fan_in = int(self.thresholds.get("fan_in_24h", 5))
        multi_bank = int(self.thresholds.get("multi_bank_24h", 3))
        pass_through = self.thresholds.get("pass_through_ratio_1h", 0.8)
        dwell_min = self.thresholds.get("median_dwell_minutes", 30.0)
        declared_ratio = self.thresholds.get("declared_ratio_30d", 5.0)

        indicators: dict[str, tuple[bool, str]] = {
            "account_young_30d": (mule.account_age_days <= young_days, "PAYEE_ACCOUNT_YOUNG"),
            "fan_in_ge_5_24h": (mule.distinct_payers_24h >= fan_in, "PAYEE_FAN_IN_HIGH"),
            "multi_bank_ge_3_24h": (mule.distinct_payer_banks_24h >= multi_bank, "PAYEE_MULTI_BANK_FAN_IN"),
            "pass_through_ge_0_8": (
                mule.pass_through_ratio_1h is not None and mule.pass_through_ratio_1h >= pass_through,
                "PAYEE_PASS_THROUGH_FAST",
            ),
            "median_dwell_le_30m": (
                mule.median_dwell_minutes is not None and mule.median_dwell_minutes <= dwell_min,
                "PAYEE_SHORT_DWELL",
            ),
            "declared_ratio_ge_5": (
                mule.declared_ratio_30d is not None and mule.declared_ratio_30d >= declared_ratio,
                "DECLARED_PROFILE_MISMATCH",
            ),
            "dormant_reactivated": (mule.dormant_reactivated, "PAYEE_DORMANT_REACTIVATED"),
            "new_device_before_burst": (mule.new_device_before_burst, "NEW_DEVICE"),
        }

        z = self.intercept
        fired: list[str] = []
        contributions: list[tuple[str, float]] = []
        for ind_key, (active, reason_code) in indicators.items():
            if active:
                w = self.weights.get(ind_key, 0.0)
                z += w
                fired.append(ind_key)
                contributions.append((reason_code, w))

        prob = sigmoid(z)
        return ModelScoreResult(
            score=prob,
            band=risk_band(prob),
            model_label=self.model_label,
            top_reasons=_top_reasons_sorted(contributions),
            fired_indicators=tuple(fired),
        )


def _payee_reasons(
    parts: list[tuple[str, float]],
    consortium: str | None,
    mobile: str | None,
    revoked: bool,
) -> tuple[str, ...]:
    ordered = sorted(parts, key=lambda pair: (-pair[1], pair[0]))
    reasons: list[str] = []
    for basis, val in ordered:
        if basis == "consortium":
            if consortium == "CONFIRMED_MULE":
                reasons.append("PAYEE_CONSORTIUM_CONFIRMED")
            elif consortium == "SUSPECT":
                reasons.append("PAYEE_CONSORTIUM_SUSPECT")
        elif basis == "local" and val >= 0.60:  # noqa: PLR2004
            reasons.append("PAYEE_MULE_SCORE_HIGH")
        elif basis == "mobile":
            if mobile == "VERY_HIGH":
                reasons.append("PAYEE_MOBILE_RISK_VERY_HIGH")
            elif mobile == "HIGH":
                reasons.append("PAYEE_MOBILE_RISK_HIGH")
        elif basis == "revoked" and revoked:
            reasons.append("PAYEE_CONSORTIUM_CONFIRMED")
    return tuple(dict.fromkeys(reasons))


def fuse_payee_risk(
    *,
    local: float | None,
    consortium: str | None,
    mobile: str | None,
    revoked: bool,
) -> PayeeRiskFused:
    """Fuse local mule score, cross-bank consortium, mobile risk feed, and revocation (S9.8)."""
    candidates: list[tuple[str, float | None]] = [
        ("local", local),
        ("consortium", DEFAULT_CONSORTIUM_PRIOR.get(consortium) if consortium else None),
        ("mobile", DEFAULT_MOBILE_PRIOR.get(mobile) if mobile else None),
        ("revoked", 0.95 if revoked else None),
    ]
    present = [(k, v) for k, v in candidates if v is not None]
    if not present:
        return PayeeRiskFused(
            score=0.0,
            band="LOW",
            basis="NO_SIGNAL",
            reasons=(),
            consortium_level=consortium,
        )

    if consortium == "CLEARED" and local is not None:
        present = [p for p in present if p[0] != "consortium"]

    basis, top_score = max(present, key=lambda pair: pair[1])
    return PayeeRiskFused(
        score=top_score,
        band=risk_band(top_score),
        basis=basis,
        reasons=_payee_reasons(present, consortium, mobile, revoked),
        consortium_level=consortium,
    )
