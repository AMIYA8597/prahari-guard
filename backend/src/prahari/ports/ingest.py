"""Ports for ingestion and risk-feed persistence."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal, Protocol
from uuid import UUID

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


@dataclass(frozen=True)
class UpsertCustomerCmd:
    id: UUID
    tenant_id: UUID
    external_ref: str
    customer_type: CustomerType
    full_name_enc: bytes
    mobile_enc: bytes | None
    mobile_bidx: bytes | None
    email_enc: bytes | None
    birth_year: int | None
    is_person_with_disability: bool
    preferred_language: Language
    kyc_risk_category: KycRiskCategory
    now: datetime


@dataclass(frozen=True)
class UpsertAccountCmd:
    id: UUID
    tenant_id: UUID
    customer_id: UUID
    account_number_enc: bytes
    account_bidx: bytes
    ifsc: str
    account_type: AccountType
    status: AccountStatus
    opened_at: datetime
    closed_at: datetime | None
    declared_profile: dict[str, Any]
    balance_paise: int
    balance_as_of: datetime | None
    now: datetime


@dataclass(frozen=True)
class InsertLiquidityEventCmd:
    id: UUID
    tenant_id: UUID
    customer_id: UUID
    account_id: UUID | None
    kind: LiquidityEventKind
    amount_paise: int
    occurred_at: datetime
    created_at: datetime


@dataclass(frozen=True)
class IngestTransactionCmd:
    id: UUID
    tenant_id: UUID
    occurred_at: datetime
    txn_ref: str
    rrn: str | None
    rail: PaymentRail
    direction: TxnDirection
    account_id: UUID
    counterparty_kind: CounterpartyKind | None
    counterparty_bidx: bytes | None
    counterparty_net_id: bytes | None
    counterparty_bank_code: str | None
    amount_paise: int
    balance_after_paise: int | None
    channel: TxnChannel | None
    device_bidx: bytes | None
    device_net_id: bytes | None
    status: TxnStatus
    decision_id: UUID | None
    payload_hash: bytes
    outbox_id: UUID
    created_at: datetime


@dataclass(frozen=True)
class MobileRiskRow:
    net_id: bytes
    level: MobileRiskLevel
    source: str
    listed_at: datetime
    expires_at: datetime | None


@dataclass(frozen=True)
class RevokedMobileRow:
    net_id: bytes
    revoked_at: datetime


class IngestRepository(Protocol):
    async def get_tenant_bank_code(self, tenant_id: UUID) -> str | None: ...

    async def upsert_customer(self, cmd: UpsertCustomerCmd) -> tuple[UUID, bool]: ...

    async def find_customer_id(self, tenant_id: UUID, external_ref: str) -> UUID | None: ...

    async def upsert_account(self, cmd: UpsertAccountCmd) -> tuple[UUID, bool]: ...

    async def find_account_id(self, tenant_id: UUID, account_bidx: bytes) -> UUID | None: ...

    async def upsert_vpa(
        self,
        *,
        tenant_id: UUID,
        vpa_bidx: bytes,
        account_id: UUID,
        net_id: bytes,
        created_at: datetime,
    ) -> None: ...

    async def insert_liquidity_event(self, cmd: InsertLiquidityEventCmd) -> UUID: ...

    async def ingest_transaction(
        self, cmd: IngestTransactionCmd
    ) -> tuple[UUID, Literal["created", "duplicate", "conflict"]]: ...

    async def ingest_transactions_chunk(
        self, cmds: list[IngestTransactionCmd]
    ) -> list[tuple[UUID, Literal["created", "duplicate", "conflict"]]]: ...


class RiskFeedRepository(Protocol):
    async def upsert_mobile_risk(self, rows: list[MobileRiskRow]) -> int: ...

    async def upsert_revoked_mobiles(self, rows: list[RevokedMobileRow]) -> int: ...
