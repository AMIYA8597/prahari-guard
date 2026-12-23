"""Pydantic v2 DTOs for Phase B6 payment scoring, transitions, customer controls, policies, and models."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

from prahari.domain.enums import (
    ActorType,
    CounterpartyKind,
    DecisionAction,
    ModelFormat,
    ModelKind,
    ModelStatus,
    PaymentRail,
    PaymentState,
    PolicyStatus,
    TxnChannel,
)
from prahari.domain.scoring import RiskBand


class ScorePayerRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_ref: str = Field(min_length=3, max_length=128)
    customer_ref: str = Field(min_length=2, max_length=128)


class ScorePayeeRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: CounterpartyKind
    vpa: str | None = Field(default=None, min_length=3, max_length=128)
    ifsc: str | None = Field(default=None, min_length=11, max_length=11)
    account_number: str | None = Field(default=None, min_length=4, max_length=34)
    mobile: str | None = Field(default=None, min_length=10, max_length=16)
    verified_merchant: bool = False

    @model_validator(mode="after")
    def _validate_target(self) -> ScorePayeeRef:
        if self.kind is CounterpartyKind.VPA and not self.vpa:
            msg = "vpa is required when payee.kind is VPA"
            raise ValueError(msg)
        if self.kind is CounterpartyKind.ACCOUNT and not self.account_number:
            msg = "account_number is required when payee.kind is ACCOUNT"
            raise ValueError(msg)
        # An account number is only an identity together with its bank: without the IFSC
        # the consortium, mule-score and payee-history lookups would hit the wrong account.
        if self.account_number and not self.ifsc:
            msg = "ifsc is required with account_number"
            raise ValueError(msg)
        if self.kind not in (CounterpartyKind.VPA, CounterpartyKind.ACCOUNT) and not (
            self.vpa or self.mobile or self.account_number
        ):
            msg = f"payee.kind {self.kind.value} needs a vpa, mobile or account_number"
            raise ValueError(msg)
        return self


class ScoreSessionSignals(BaseModel):
    model_config = ConfigDict(extra="forbid")

    device_id: str | None = Field(default=None, min_length=1, max_length=128)
    new_device: bool = False
    on_active_call: bool = False
    call_duration_seconds: int = Field(default=0, ge=0, le=86400)
    screen_share_active: bool = False
    remote_access_app_present: bool = False


class ScorePaymentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    txn_ref: str = Field(min_length=3, max_length=128)
    rail: PaymentRail
    initiated_at: AwareDatetime  # naive times would be read as server-local (R6)
    payer: ScorePayerRef
    payee: ScorePayeeRef
    amount_paise: int = Field(ge=1, le=1_000_000_000_000)
    channel: TxnChannel = TxnChannel.MOBILE_APP
    session: ScoreSessionSignals = Field(default_factory=ScoreSessionSignals)


class PayerRiskSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    score: float
    band: RiskBand
    model: str


class PayeeRiskSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    score: float
    band: RiskBand
    basis: str
    consortium_level: str | None = None


class CustomerWarningMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    template_id: str
    language: str
    text: str


class ScorePaymentResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision_id: UUID
    action: DecisionAction
    state: PaymentState
    obligations: list[str]
    delay_seconds: int | None = None
    confirm_expires_at: datetime | None = None
    release_at: datetime | None = None
    payer_risk: PayerRiskSummary
    payee_risk: PayeeRiskSummary
    reasons: list[str]
    customer_message: CustomerWarningMessage | None = None
    policy_version: str
    degraded: bool
    server_latency_ms: float


class PaymentOutcomeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    outcome: Literal["EXECUTED", "FAILED"]
    occurred_at: AwareDatetime | None = None
    rrn: str | None = Field(default=None, max_length=64)


class TrustedConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["CONFIRM", "REJECT"]
    confirmer_mobile: str = Field(min_length=10, max_length=16)
    reason: str | None = Field(default=None, max_length=256)


class PaymentReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["RELEASE", "DECLINE"]
    reason: str = Field(min_length=5, max_length=512)


class PaymentCancelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=256)


class PaymentEventOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    from_state: PaymentState | None = None
    to_state: PaymentState
    event: str
    actor_type: ActorType
    actor_id: str
    effective_at: datetime
    recorded_at: datetime
    details: dict[str, Any]


class PaymentDecisionDetailOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    txn_ref: str
    created_at: datetime
    payer_account_id: UUID
    payer_customer_id: UUID
    amount_paise: int
    rail: PaymentRail
    action: DecisionAction
    obligations: list[str]
    delay_seconds: int | None = None
    reason_codes: list[str]
    payer_score: float
    payee_score: float | None = None
    policy_version: str
    state: PaymentState
    state_changed_at: datetime
    release_at: datetime | None = None
    confirm_expires_at: datetime | None = None
    next_deadline_at: datetime | None = None
    degraded: bool
    version: int
    timeline: list[PaymentEventOut] = Field(default_factory=list)


class PaymentDecisionListOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[PaymentDecisionDetailOut]
    next_cursor: str | None = None
    has_more: bool


class KillSwitchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kill_switch_on: bool


class TrustedContactRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=120)
    mobile: str = Field(min_length=10, max_length=16)


class TrustedContactOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    trusted_contact_id: UUID
    set_at: datetime
    effective_from: datetime


class WhitelistPayeeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    payer_account_ref: str = Field(min_length=3, max_length=128)
    payee_identifier: str = Field(min_length=3, max_length=128)


class WhitelistPayeeOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    whitelisted_at: datetime
    whitelist_effective_at: datetime


class PolicyUpsertRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: dict[str, Any]


class PolicyOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: str
    content: dict[str, Any]
    content_hash: str
    status: PolicyStatus
    simulation: dict[str, Any] | None = None
    created_by: UUID
    approved_by: UUID | None = None
    created_at: datetime
    activated_at: datetime | None = None


_SAFE_ARTIFACT_URI_RE = re.compile(
    r"^(?:supabase://[a-z0-9._\-/]+|s3://[a-z0-9._\-/]+|local://[a-zA-Z0-9._\-/]+|models/[a-zA-Z0-9._\-/]+)$"
)
_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")


class CreateModelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=64)
    version: str = Field(min_length=1, max_length=32)
    kind: ModelKind
    format: ModelFormat = ModelFormat.BUILTIN
    artifact_uri: str | None = Field(default=None, max_length=256)
    artifact_sha256: str | None = Field(default=None, min_length=64, max_length=64)
    feature_schema_version: str = Field(default="fs-1", min_length=2, max_length=32)
    metrics: dict[str, Any] = Field(default_factory=dict)
    status: ModelStatus = ModelStatus.REGISTERED

    @field_validator("artifact_uri")
    @classmethod
    def _validate_artifact_uri(cls, val: str | None) -> str | None:
        if val is None:
            return None
        if ".." in val or not _SAFE_ARTIFACT_URI_RE.fullmatch(val):
            msg = (
                "artifact_uri must be a safe supabase://, s3://, local://, or models/ path without traversal"
            )
            raise ValueError(msg)
        return val

    @field_validator("artifact_sha256")
    @classmethod
    def _validate_sha256(cls, val: str | None) -> str | None:
        if val is None:
            return None
        lowered = val.lower()
        if not _SHA256_HEX_RE.fullmatch(lowered):
            msg = "artifact_sha256 must be a 64-character lowercase hex digest"
            raise ValueError(msg)
        return lowered


class ModelOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    name: str
    version: str
    kind: str
    format: str
    artifact_uri: str | None = None
    artifact_sha256: str | None = None
    feature_schema_version: str
    metrics: dict[str, Any]
    status: str
    created_at: datetime
    promoted_at: datetime | None = None
