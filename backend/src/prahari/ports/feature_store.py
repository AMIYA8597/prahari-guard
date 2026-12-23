"""Port interface and DTOs for the online and batch feature store."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol, runtime_checkable
from uuid import UUID

from prahari.domain.features.schema import FeatureSchemaFs1, MuleFeatureVector

FeatureSource = Literal["memory", "redis", "postgres", "degraded"]


@dataclass(frozen=True, slots=True)
class FeatureReadQuery:
    """Lookup keys for reading a real-time `fs-1` scoring feature vector."""

    tenant_id: UUID
    payer_account_id: UUID
    payer_customer_id: UUID
    payee_bidx: bytes
    payee_net_id: bytes | None
    now: datetime


@dataclass(frozen=True, slots=True)
class PaymentAttemptEvent:
    """Outgoing payment scoring attempt recorded into sliding velocity windows."""

    tenant_id: UUID
    payer_account_id: UUID
    decision_id: UUID
    amount_paise: int
    payee_bidx: bytes
    at: datetime
    is_new_payee: bool


@dataclass(frozen=True, slots=True)
class PaymentExecutedEvent:
    """Settled/executed payment event updating Welford baseline and payee_edges."""

    tenant_id: UUID
    payer_account_id: UUID
    payee_bidx: bytes
    amount_paise: int
    at: datetime


@dataclass(frozen=True, slots=True)
class AccountRegistration:
    """Account metadata registered for local payee and mule feature computation."""

    tenant_id: UUID
    account_id: UUID
    account_bidx: bytes
    opened_at: datetime
    account_type_class: str = "INDIVIDUAL"
    expected_monthly_credit_paise: int | None = None
    verified_merchant: bool = False
    vpa_bidxes: tuple[bytes, ...] = ()


@dataclass(frozen=True, slots=True)
class FeatureReadResult:
    """Result of reading real-time scoring features for a payment."""

    features: FeatureSchemaFs1
    degraded: bool
    source: FeatureSource


@dataclass(frozen=True, slots=True)
class TransactionFeatureEvent:
    """Confirmed/observed transaction facts synced into the feature store."""

    tenant_id: UUID
    account_id: UUID
    occurred_at: datetime
    direction: Literal["CREDIT", "DEBIT"]
    amount_paise: int
    counterparty_bidx: bytes | None = None
    counterparty_net_id: bytes | None = None
    counterparty_bank_code: str | None = None
    device_changed_before: bool = False
    is_settled: bool = True


REFERENCE_SIGNAL_FIELDS: tuple[str, ...] = (
    "liquidity_event_72h",
    "payer_median_daily_outflow_30d_paise",
    "first_time_payee",
    "payee_payment_count",
    "payee_total_paise",
    "payee_whitelisted_effective",
    "payee_local_mule_score",
    "payee_consortium_level",
    "payee_mobile_risk_level",
    "payee_revoked_mobile",
    "payee_account_age_days",
    "payee_account_type_class",
    "payee_verified_merchant",
)
"""`fs-1` fields owned by authoritative reference data (Postgres), not by streaming counters."""


@dataclass(frozen=True, slots=True)
class ReferenceSignals:
    """Authoritative payer-context and payee-risk signals read from the system of record."""

    liquidity_event_72h: bool
    payer_median_daily_outflow_30d_paise: int | None
    payee_payment_count: int
    payee_total_paise: int
    payee_whitelisted_effective: bool
    payee_local_mule_score: float | None
    payee_consortium_level: str | None
    payee_mobile_risk_level: str | None
    payee_revoked_mobile: bool
    payee_account_age_days: int | None
    payee_account_type_class: str
    payee_verified_merchant: bool


class ReferenceSignalReader(Protocol):
    """Reads `REFERENCE_SIGNAL_FIELDS` from the system of record for one scoring query."""

    async def read_reference_signals(self, query: FeatureReadQuery) -> ReferenceSignals:
        """Return authoritative reference signals for the payer/payee in `query`."""
        ...


@runtime_checkable
class MuleFeatureSource(Protocol):
    """Anything that can compute ledger-backed mule features for one account."""

    async def compute_mule_features(
        self,
        *,
        tenant_id: UUID,
        account_id: UUID,
        now: datetime,
    ) -> MuleFeatureVector: ...


class FeatureStore(Protocol):
    """Unified port implemented by InMemory, Redis, Postgres, and Resilient stores."""

    async def read_scoring_features(self, query: FeatureReadQuery) -> FeatureReadResult:
        """Read full `FeatureSchemaFs1` snapshot for a payer-to-payee payment."""
        ...

    async def record_payment_attempt(self, event: PaymentAttemptEvent) -> None:
        """Record an outgoing payment attempt in sliding velocity windows."""
        ...

    async def record_payment_executed(self, event: PaymentExecutedEvent) -> None:
        """Update Welford log-amount baseline, daily median, and payee_edges on execution."""
        ...

    async def compute_mule_features(
        self,
        *,
        tenant_id: UUID,
        account_id: UUID,
        now: datetime,
    ) -> MuleFeatureVector:
        """Compute account-level mule monitoring features (24h/30d windows + FIFO dwell)."""
        ...
