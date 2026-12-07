"""Structured prediction & risk-fusion contracts matching Section 8.8 and Section 13.3."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ai.schemas.explanation_schema import ReasonContributionItem
from ai.schemas.feature_schema import SignalAvailability

RiskBand = Literal["LOW", "MEDIUM", "HIGH"]


class PayerExplanationBlock(BaseModel):
    model_config = ConfigDict(extra="forbid")

    top_reasons: list[ReasonContributionItem] = Field(default_factory=list, max_length=5)
    explanation_version: str = "exp-v1"


class PayerRiskAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_name: str = "payer_app_risk"
    model_version: str
    calibrator_version: str | None = None
    feature_schema_version: str
    raw_score: float = Field(ge=0.0, le=1.0)
    calibrated_score: float = Field(ge=0.0, le=1.0)
    risk_band: RiskBand
    status: SignalAvailability = "AVAILABLE"
    explanation: PayerExplanationBlock = Field(default_factory=PayerExplanationBlock)
    prediction_timestamp: datetime
    inference_duration_ms: float = Field(ge=0.0, default=0.0)
    requires_policy_evaluation: bool = True


class BeneficiaryRiskAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    beneficiary_ref: str
    score: float | None = Field(default=None, ge=0.0, le=1.0)
    risk_band: RiskBand | None = None
    status: SignalAvailability
    model_version: str | None = None
    computed_at: datetime | None = None
    consortium_level: str | None = None
    mobile_risk_level: str | None = None
    revoked_mobile: bool = False
    top_reasons: list[str] = Field(default_factory=list)


class ComponentAssessmentSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    score: float | None = Field(default=None, ge=0.0, le=1.0)
    status: SignalAvailability
    model_version: str | None = None


class CombinedAssessmentSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    score: float = Field(ge=0.0, le=1.0)
    risk_band: RiskBand
    reason_codes: list[str] = Field(default_factory=list)


class CombinedRiskAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fusion_version: str = "fusion-v1"
    payer_assessment: ComponentAssessmentSummary
    beneficiary_assessment: ComponentAssessmentSummary
    combined_assessment: CombinedAssessmentSummary
    contributing_signals: list[str] = Field(default_factory=list)
    missing_signals: list[str] = Field(default_factory=list)
    confidence_status: Literal["HIGH", "MEDIUM", "DEGRADED"] = "HIGH"
    policy_evaluation_required: bool = True
