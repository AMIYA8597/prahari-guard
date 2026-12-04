"""In-memory repositories for B4 ingestion and risk-feed API tests."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from prahari.core.crypto import constant_time_eq
from prahari.ports.ingest import (
    IngestTransactionCmd,
    InsertLiquidityEventCmd,
    MobileRiskRow,
    RevokedMobileRow,
    UpsertAccountCmd,
    UpsertCustomerCmd,
)


class FakeIngestRepository:
    """In-memory IngestRepository mirroring Postgres upserts, balance ordering, and outbox."""

    def __init__(self) -> None:
        self.bank_codes: dict[UUID, str] = {}
        self.customers: dict[tuple[UUID, str], dict[str, Any]] = {}
        self.accounts: dict[tuple[UUID, bytes], dict[str, Any]] = {}
        self.vpas: dict[tuple[UUID, bytes], dict[str, Any]] = {}
        self.liquidity_events: list[dict[str, Any]] = []
        self.txn_refs: dict[tuple[UUID, str], tuple[UUID, bytes]] = {}
        self.transactions: dict[UUID, dict[str, Any]] = {}
        self.outbox: list[dict[str, Any]] = []

    async def get_tenant_bank_code(self, tenant_id: UUID) -> str | None:
        return self.bank_codes.get(tenant_id)

    async def upsert_customer(self, cmd: UpsertCustomerCmd) -> tuple[UUID, bool]:
        key = (cmd.tenant_id, cmd.external_ref)
        existing = self.customers.get(key)
        if existing is None:
            self.customers[key] = {
                "id": cmd.id,
                "tenant_id": cmd.tenant_id,
                "external_ref": cmd.external_ref,
                "full_name_enc": cmd.full_name_enc,
                "mobile_enc": cmd.mobile_enc,
                "mobile_bidx": cmd.mobile_bidx,
                "email_enc": cmd.email_enc,
                "birth_year": cmd.birth_year,
                "is_person_with_disability": cmd.is_person_with_disability,
                "preferred_language": cmd.preferred_language,
                "kyc_risk_category": cmd.kyc_risk_category,
            }
            return cmd.id, True
        existing.update(
            {
                "full_name_enc": cmd.full_name_enc,
                "mobile_enc": cmd.mobile_enc,
                "mobile_bidx": cmd.mobile_bidx,
                "email_enc": cmd.email_enc,
                "birth_year": cmd.birth_year,
                "is_person_with_disability": cmd.is_person_with_disability,
                "preferred_language": cmd.preferred_language,
                "kyc_risk_category": cmd.kyc_risk_category,
            }
        )
        return UUID(str(existing["id"])), False

    async def find_customer_id(self, tenant_id: UUID, external_ref: str) -> UUID | None:
        rec = self.customers.get((tenant_id, external_ref))
        return UUID(str(rec["id"])) if rec is not None else None

    async def upsert_account(self, cmd: UpsertAccountCmd) -> tuple[UUID, bool]:
        key = (cmd.tenant_id, cmd.account_bidx)
        existing = self.accounts.get(key)
        if existing is None:
            self.accounts[key] = {
                "id": cmd.id,
                "tenant_id": cmd.tenant_id,
                "customer_id": cmd.customer_id,
                "account_number_enc": cmd.account_number_enc,
                "account_bidx": cmd.account_bidx,
                "ifsc": cmd.ifsc,
                "account_type": cmd.account_type,
                "status": cmd.status,
                "opened_at": cmd.opened_at,
                "closed_at": cmd.closed_at,
                "declared_profile": cmd.declared_profile,
                "balance_paise": cmd.balance_paise,
                "balance_as_of": cmd.balance_as_of,
            }
            return cmd.id, True
        existing["status"] = cmd.status
        existing["declared_profile"] = cmd.declared_profile
        cur_as_of = existing["balance_as_of"]
        if cmd.balance_as_of is not None and (cur_as_of is None or cmd.balance_as_of >= cur_as_of):
            existing["balance_paise"] = cmd.balance_paise
            existing["balance_as_of"] = cmd.balance_as_of
        return UUID(str(existing["id"])), False

    async def find_account_id(self, tenant_id: UUID, account_bidx: bytes) -> UUID | None:
        rec = self.accounts.get((tenant_id, account_bidx))
        return UUID(str(rec["id"])) if rec is not None else None

    async def upsert_vpa(
        self,
        *,
        tenant_id: UUID,
        vpa_bidx: bytes,
        account_id: UUID,
        net_id: bytes,
        created_at: datetime,
    ) -> None:
        self.vpas[(tenant_id, vpa_bidx)] = {
            "account_id": account_id,
            "net_id": net_id,
            "created_at": created_at,
        }

    async def insert_liquidity_event(self, cmd: InsertLiquidityEventCmd) -> UUID:
        self.liquidity_events.append(
            {
                "id": cmd.id,
                "tenant_id": cmd.tenant_id,
                "customer_id": cmd.customer_id,
                "account_id": cmd.account_id,
                "kind": cmd.kind,
                "amount_paise": cmd.amount_paise,
                "occurred_at": cmd.occurred_at,
            }
        )
        return cmd.id

    async def ingest_transaction(
        self, cmd: IngestTransactionCmd
    ) -> tuple[UUID, Literal["created", "duplicate", "conflict"]]:
        ref_key = (cmd.tenant_id, cmd.txn_ref)
        existing = self.txn_refs.get(ref_key)
        if existing is not None:
            existing_id, existing_hash = existing
            if not constant_time_eq(existing_hash, cmd.payload_hash):
                return existing_id, "conflict"
            return existing_id, "duplicate"

        self.txn_refs[ref_key] = (cmd.id, cmd.payload_hash)
        self.transactions[cmd.id] = {
            "id": cmd.id,
            "tenant_id": cmd.tenant_id,
            "txn_ref": cmd.txn_ref,
            "account_id": cmd.account_id,
            "amount_paise": cmd.amount_paise,
            "occurred_at": cmd.occurred_at,
        }
        if cmd.balance_after_paise is not None:
            for acct in self.accounts.values():
                if acct["id"] == cmd.account_id and acct["tenant_id"] == cmd.tenant_id:
                    cur_as_of = acct["balance_as_of"]
                    if cur_as_of is None or cur_as_of < cmd.occurred_at:
                        acct["balance_paise"] = cmd.balance_after_paise
                        acct["balance_as_of"] = cmd.occurred_at
                    break
        self.outbox.append(
            {
                "id": cmd.outbox_id,
                "tenant_id": cmd.tenant_id,
                "topic": "transaction.ingested",
                "payload": {
                    "txn_id": str(cmd.id),
                    "account_id": str(cmd.account_id),
                    "direction": cmd.direction.value,
                    "amount_paise": cmd.amount_paise,
                },
            }
        )
        return cmd.id, "created"

    async def ingest_transactions_chunk(
        self, cmds: list[IngestTransactionCmd]
    ) -> list[tuple[UUID, Literal["created", "duplicate", "conflict"]]]:
        return [await self.ingest_transaction(cmd) for cmd in cmds]


class FakeRiskFeedRepository:
    def __init__(self) -> None:
        self.mobile_risk: dict[bytes, MobileRiskRow] = {}
        self.revoked_mobiles: dict[bytes, RevokedMobileRow] = {}

    async def upsert_mobile_risk(self, rows: list[MobileRiskRow]) -> int:
        for r in rows:
            self.mobile_risk[r.net_id] = r
        return len(rows)

    async def upsert_revoked_mobiles(self, rows: list[RevokedMobileRow]) -> int:
        for r in rows:
            self.revoked_mobiles[r.net_id] = r
        return len(rows)
