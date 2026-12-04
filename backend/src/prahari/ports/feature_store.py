"""Port interface and DTOs for the online and batch feature store."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol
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
