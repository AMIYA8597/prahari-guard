"""Ingestion command/result models shared by the application layer and the HTTP API.

They live in the application layer so use cases never import from `prahari.api` (R17);
`prahari.api.schemas.ingest` re-exports them for the routers.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from prahari.core.money import BALANCE_PAISE_BOUND
from prahari.domain.enums import (
    AccountStatus,
    AccountType,
    CounterpartyKind,
    CustomerType,
    KycRiskCategory,
    Language,
    LiquidityEventKind,
    MobileRiskLevel,
    PaymentRail,
    TxnChannel,
    TxnDirection,
    TxnStatus,
)


def _require_tz(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        msg = "Datetime must include timezone offset"
        raise ValueError(msg)
    return dt


class UpsertCustomerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    customer_type: CustomerType
    full_name: str = Field(min_length=1, max_length=160)
    mobile: str | None = Field(default=None, min_length=8, max_length=24)
    email: str | None = Field(default=None, min_length=3, max_length=254)
    birth_year: int | None = Field(default=None, ge=1900, le=2100)
    is_person_with_disability: bool = False
    preferred_language: Language = Language.EN
    kyc_risk_category: KycRiskCategory = KycRiskCategory.LOW


class UpsertCustomerResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    customer_id: UUID
    external_ref: str
    created: bool


class DeclaredProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    occupation: str = Field(min_length=1, max_length=80)
    income_band: str = Field(min_length=1, max_length=40)
    expected_monthly_credit_paise: int = Field(ge=0)
    expected_monthly_txn_count: int = Field(ge=0, le=100_000)


class UpsertAccountRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    customer_ref: str = Field(min_length=1, max_length=64)
    ifsc: str = Field(pattern=r"^[A-Z]{4}0[A-Z0-9]{6}$")
    account_number: str = Field(min_length=4, max_length=36)
    account_type: AccountType
    status: AccountStatus = AccountStatus.ACTIVE
    opened_at: datetime
    closed_at: datetime | None = None
    declared_profile: DeclaredProfile
    balance_paise: int = Field(default=0, ge=-BALANCE_PAISE_BOUND, le=BALANCE_PAISE_BOUND)
    balance_as_of: datetime | None = None

    @field_validator("opened_at")
    @classmethod
    def _check_opened_tz(cls, v: datetime) -> datetime:
        return _require_tz(v)

    @field_validator("closed_at", "balance_as_of")
    @classmethod
    def _check_opt_tz(cls, v: datetime | None) -> datetime | None:
        return _require_tz(v) if v is not None else None


class UpsertAccountResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_id: UUID
    ifsc: str
    created: bool


class AddVpaRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vpa: str = Field(pattern=r"^[a-zA-Z0-9.\-_]{2,256}@[a-zA-Z][a-zA-Z0-9]{1,63}$")
    ifsc: str | None = Field(default=None, pattern=r"^[A-Z]{4}0[A-Z0-9]{6}$")


class AddVpaResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_id: UUID
    vpa_normalised: str


class LiquidityEventRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    customer_ref: str = Field(min_length=1, max_length=64)
    account_ref: str | None = Field(default=None, min_length=1, max_length=64)
    ifsc: str | None = Field(default=None, pattern=r"^[A-Z]{4}0[A-Z0-9]{6}$")
    kind: LiquidityEventKind
    amount_paise: int = Field(gt=0)
    occurred_at: datetime

    @field_validator("occurred_at")
    @classmethod
    def _check_tz(cls, v: datetime) -> datetime:
        return _require_tz(v)


class LiquidityEventResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    liquidity_event_id: UUID


class IngestTransactionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    txn_ref: str = Field(min_length=1, max_length=64)
    occurred_at: datetime
    rrn: str | None = Field(default=None, pattern=r"^[0-9]{12}$")
    rail: PaymentRail
    direction: TxnDirection
    account_ref: str = Field(min_length=1, max_length=64)
    ifsc: str | None = Field(default=None, pattern=r"^[A-Z]{4}0[A-Z0-9]{6}$")
    counterparty_kind: CounterpartyKind | None = None
    counterparty_identifier: str | None = Field(default=None, min_length=1, max_length=320)
    counterparty_bank_code: str | None = Field(default=None, pattern=r"^[A-Z]{4}$")
    amount_paise: int = Field(gt=0)
    balance_after_paise: int | None = Field(default=None, ge=-BALANCE_PAISE_BOUND, le=BALANCE_PAISE_BOUND)
    channel: TxnChannel | None = None
    device_id: str | None = Field(default=None, min_length=1, max_length=128)
    status: TxnStatus = TxnStatus.COMPLETED
    decision_id: UUID | None = None

    @field_validator("occurred_at")
    @classmethod
    def _check_tz(cls, v: datetime) -> datetime:
        return _require_tz(v)


class IngestTransactionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    transaction_id: UUID
    txn_ref: str
    status: Literal["created", "duplicate"]


class BatchTransactionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[IngestTransactionRequest] = Field(min_length=1, max_length=1000)


class BatchItemResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    index: int
    status: Literal["created", "duplicate", "error"]
    id: UUID | None = None
    error: str | None = None


class BatchSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total: int
    created: int
    duplicate: int
    error: int


class BatchTransactionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    results: list[BatchItemResult]
    summary: BatchSummary


class MobileRiskEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mobile: str = Field(min_length=8, max_length=24)
    level: MobileRiskLevel
    source: str = Field(min_length=1, max_length=64)
    listed_at: datetime
    expires_at: datetime | None = None

    @field_validator("listed_at")
    @classmethod
    def _check_listed_tz(cls, v: datetime) -> datetime:
        return _require_tz(v)

    @field_validator("expires_at")
    @classmethod
    def _check_exp_tz(cls, v: datetime | None) -> datetime | None:
        return _require_tz(v) if v is not None else None


class MobileRiskBulkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[MobileRiskEntry] = Field(min_length=1, max_length=1000)


class RevokedMobileEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mobile: str = Field(min_length=8, max_length=24)
    revoked_at: datetime

    @field_validator("revoked_at")
    @classmethod
    def _check_revoked_tz(cls, v: datetime) -> datetime:
        return _require_tz(v)


class RevokedMobileBulkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[RevokedMobileEntry] = Field(min_length=1, max_length=1000)


class RiskFeedBulkResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    upserted: int
