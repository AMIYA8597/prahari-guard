"""Use cases for ingesting customers, accounts, VPAs, liquidity events, transactions, and risk feeds."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from prahari.application.ingest.schemas import (
    AddVpaRequest,
    AddVpaResponse,
    BatchItemResult,
    BatchSummary,
    BatchTransactionRequest,
    BatchTransactionResponse,
    IngestTransactionRequest,
    IngestTransactionResponse,
    LiquidityEventRequest,
    LiquidityEventResponse,
    MobileRiskBulkRequest,
    RevokedMobileBulkRequest,
    RiskFeedBulkResponse,
    UpsertAccountRequest,
    UpsertAccountResponse,
    UpsertCustomerRequest,
    UpsertCustomerResponse,
)
from prahari.core.clock import Clock
from prahari.core.crypto import AesGcmKeyring, BlindIndexer, ConsortiumHasher, KeyProvider, normalise
from prahari.core.errors import IdempotencyConflictError, NotFoundError, ValidationError
from prahari.core.ids import new_id
from prahari.domain.enums import CounterpartyKind, IdentifierType
from prahari.ports.ingest import (
    IngestRepository,
    IngestTransactionCmd,
    InsertLiquidityEventCmd,
    MobileRiskRow,
    RevokedMobileRow,
    RiskFeedRepository,
    UpsertAccountCmd,
    UpsertCustomerCmd,
)
from prahari.settings import Settings

BATCH_CHUNK_SIZE = 200


def _payload_sha256(payload: dict[str, Any]) -> bytes:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return hashlib.sha256(encoded).digest()


def _resolve_account_lookup_ref(account_ref: str, ifsc: str | None) -> str:
    if ":" in account_ref:
        return account_ref
    if ifsc is not None:
        return f"{ifsc}:{account_ref}"
    msg = "Account reference must be 'IFSC:account_number' or accompanied by ifsc"
    raise ValidationError(msg)


@dataclass
class IngestService:
    """Orchestrates tenant-scoped ingestion with encryption, blind indexing, and idempotency."""

    repo: IngestRepository
    settings: Settings
    clock: Clock
    key_provider: KeyProvider | None = None

    def _crypto(self) -> tuple[AesGcmKeyring, BlindIndexer, ConsortiumHasher]:
        if self.key_provider is not None:
            return (
                self.key_provider.get_pii_keyring(),
                BlindIndexer(self.key_provider.get_blind_index_key()),
                self.key_provider.get_consortium_hasher(),
            )
        return (
            AesGcmKeyring(self.settings.pii_keys, self.settings.PII_ACTIVE_KID),
            BlindIndexer(self.settings.blind_index_key_bytes),
            ConsortiumHasher(self.settings.consortium_keys, self.settings.CONSORTIUM_ACTIVE_KID),
        )

    async def upsert_customer(
        self,
        tenant_id: UUID,
        external_ref: str,
        payload: UpsertCustomerRequest,
    ) -> UpsertCustomerResponse:
        keyring, blind, _ = self._crypto()
        aad = str(tenant_id).encode("utf-8")
        full_name_enc = keyring.encrypt(payload.full_name, aad=aad)
        mobile_enc = keyring.encrypt(payload.mobile, aad=aad) if payload.mobile else None
        mobile_bidx = blind.digest(IdentifierType.MOBILE, payload.mobile) if payload.mobile else None
        email_enc = keyring.encrypt(payload.email, aad=aad) if payload.email else None

        cust_id, created = await self.repo.upsert_customer(
            UpsertCustomerCmd(
                id=new_id(),
                tenant_id=tenant_id,
                external_ref=external_ref,
                customer_type=payload.customer_type,
                full_name_enc=full_name_enc,
                mobile_enc=mobile_enc,
                mobile_bidx=mobile_bidx,
                email_enc=email_enc,
                birth_year=payload.birth_year,
                is_person_with_disability=payload.is_person_with_disability,
                preferred_language=payload.preferred_language,
                kyc_risk_category=payload.kyc_risk_category,
                now=self.clock.now(),
            )
        )
        return UpsertCustomerResponse(customer_id=cust_id, external_ref=external_ref, created=created)

    async def upsert_account(
        self,
        tenant_id: UUID,
        account_ref: str,
        payload: UpsertAccountRequest,
    ) -> UpsertAccountResponse:
        customer_id = await self.repo.find_customer_id(tenant_id, payload.customer_ref)
        if customer_id is None:
            msg = f"Customer {payload.customer_ref!r} not found"
            raise NotFoundError(msg)

        canonical_acct = f"{payload.ifsc}:{payload.account_number}"
        if ":" in account_ref and normalise(IdentifierType.ACCOUNT, account_ref) != normalise(
            IdentifierType.ACCOUNT, canonical_acct
        ):
            msg = "Path account_ref does not match body ifsc:account_number"
            raise ValidationError(msg)

        keyring, blind, _ = self._crypto()
        aad = str(tenant_id).encode("utf-8")
        acct_enc = keyring.encrypt(payload.account_number, aad=aad)
        acct_bidx = blind.digest(IdentifierType.ACCOUNT, canonical_acct)

        acct_id, created = await self.repo.upsert_account(
            UpsertAccountCmd(
                id=new_id(),
                tenant_id=tenant_id,
                customer_id=customer_id,
                account_number_enc=acct_enc,
                account_bidx=acct_bidx,
                ifsc=payload.ifsc,
                account_type=payload.account_type,
                status=payload.status,
                opened_at=payload.opened_at,
                closed_at=payload.closed_at,
                declared_profile=payload.declared_profile.model_dump(mode="json"),
                balance_paise=payload.balance_paise,
                balance_as_of=payload.balance_as_of,
                now=self.clock.now(),
            )
        )
        return UpsertAccountResponse(account_id=acct_id, ifsc=payload.ifsc, created=created)

    async def add_vpa(
        self,
        tenant_id: UUID,
        account_ref: str,
        payload: AddVpaRequest,
    ) -> AddVpaResponse:
        _, blind, consortium = self._crypto()
        acct_lookup = _resolve_account_lookup_ref(account_ref, payload.ifsc)
        acct_bidx = blind.digest(IdentifierType.ACCOUNT, acct_lookup)
        account_id = await self.repo.find_account_id(tenant_id, acct_bidx)
        if account_id is None:
            msg = "Account not found"
            raise NotFoundError(msg)

        norm_vpa = normalise(IdentifierType.VPA, payload.vpa)
        vpa_bidx = blind.digest(IdentifierType.VPA, norm_vpa)
        _, vpa_net_id = consortium.net_id(IdentifierType.VPA, norm_vpa)
        await self.repo.upsert_vpa(
            tenant_id=tenant_id,
            vpa_bidx=vpa_bidx,
            account_id=account_id,
            net_id=vpa_net_id,
            created_at=self.clock.now(),
        )
        return AddVpaResponse(account_id=account_id, vpa_normalised=norm_vpa)

    async def record_liquidity_event(
        self,
        tenant_id: UUID,
        payload: LiquidityEventRequest,
    ) -> LiquidityEventResponse:
        customer_id = await self.repo.find_customer_id(tenant_id, payload.customer_ref)
        if customer_id is None:
            msg = f"Customer {payload.customer_ref!r} not found"
            raise NotFoundError(msg)

        account_id: UUID | None = None
        if payload.account_ref is not None:
            _, blind, _ = self._crypto()
            acct_lookup = _resolve_account_lookup_ref(payload.account_ref, payload.ifsc)
            account_id = await self.repo.find_account_id(
                tenant_id,
                blind.digest(IdentifierType.ACCOUNT, acct_lookup),
            )
            if account_id is None:
                msg = "Account not found"
                raise NotFoundError(msg)

        evt_id = await self.repo.insert_liquidity_event(
            InsertLiquidityEventCmd(
                id=new_id(),
                tenant_id=tenant_id,
                customer_id=customer_id,
                account_id=account_id,
                kind=payload.kind,
                amount_paise=payload.amount_paise,
                occurred_at=payload.occurred_at,
                created_at=self.clock.now(),
            )
        )
        return LiquidityEventResponse(liquidity_event_id=evt_id)

    def _build_txn_cmd(
        self,
        *,
        tenant_id: UUID,
        account_id: UUID,
        payload: IngestTransactionRequest,
        blind: BlindIndexer,
        consortium: ConsortiumHasher,
    ) -> IngestTransactionCmd:
        cp_bidx: bytes | None = None
        cp_net_id: bytes | None = None
        if payload.counterparty_identifier is not None:
            if payload.counterparty_kind is CounterpartyKind.VPA:
                cp_bidx = blind.digest(IdentifierType.VPA, payload.counterparty_identifier)
                _, cp_net_id = consortium.net_id(IdentifierType.VPA, payload.counterparty_identifier)
            elif payload.counterparty_kind is CounterpartyKind.ACCOUNT:
                cp_bidx = blind.digest(IdentifierType.ACCOUNT, payload.counterparty_identifier)
                _, cp_net_id = consortium.net_id(IdentifierType.ACCOUNT, payload.counterparty_identifier)
            else:
                cp_bidx = blind.digest(IdentifierType.DEVICE, payload.counterparty_identifier)

        dev_bidx: bytes | None = None
        dev_net_id: bytes | None = None
        if payload.device_id is not None:
            dev_bidx = blind.digest(IdentifierType.DEVICE, payload.device_id)
            _, dev_net_id = consortium.net_id(IdentifierType.DEVICE, payload.device_id)

        return IngestTransactionCmd(
            id=new_id(),
            tenant_id=tenant_id,
            occurred_at=payload.occurred_at,
            txn_ref=payload.txn_ref,
            rrn=payload.rrn,
            rail=payload.rail,
            direction=payload.direction,
            account_id=account_id,
            counterparty_kind=payload.counterparty_kind,
            counterparty_bidx=cp_bidx,
            counterparty_net_id=cp_net_id,
            counterparty_bank_code=payload.counterparty_bank_code,
            amount_paise=payload.amount_paise,
            balance_after_paise=payload.balance_after_paise,
            channel=payload.channel,
            device_bidx=dev_bidx,
            device_net_id=dev_net_id,
            status=payload.status,
            decision_id=payload.decision_id,
            payload_hash=_payload_sha256(payload.model_dump(mode="json")),
            outbox_id=new_id(),
            created_at=self.clock.now(),
        )

    async def ingest_transaction(
        self,
        tenant_id: UUID,
        payload: IngestTransactionRequest,
    ) -> IngestTransactionResponse:
        _, blind, consortium = self._crypto()
        acct_lookup = _resolve_account_lookup_ref(payload.account_ref, payload.ifsc)
        account_id = await self.repo.find_account_id(
            tenant_id,
            blind.digest(IdentifierType.ACCOUNT, acct_lookup),
        )
        if account_id is None:
            msg = "Account not found"
            raise NotFoundError(msg)

        cmd = self._build_txn_cmd(
            tenant_id=tenant_id,
            account_id=account_id,
            payload=payload,
            blind=blind,
            consortium=consortium,
        )
        txn_id, outcome = await self.repo.ingest_transaction(cmd)
        if outcome == "conflict":
            msg = f"txn_ref {payload.txn_ref!r} already exists with different payload"
            raise IdempotencyConflictError(msg)
        return IngestTransactionResponse(transaction_id=txn_id, txn_ref=payload.txn_ref, status=outcome)

    async def ingest_batch(
        self,
        tenant_id: UUID,
        payload: BatchTransactionRequest,
    ) -> BatchTransactionResponse:
        _, blind, consortium = self._crypto()
        account_cache: dict[str, UUID | None] = {}
        prepared: list[tuple[int, IngestTransactionCmd]] = []
        results_by_index: dict[int, BatchItemResult] = {}

        for idx, item in enumerate(payload.items):
            try:
                acct_lookup = _resolve_account_lookup_ref(item.account_ref, item.ifsc)
                if acct_lookup not in account_cache:
                    account_cache[acct_lookup] = await self.repo.find_account_id(
                        tenant_id,
                        blind.digest(IdentifierType.ACCOUNT, acct_lookup),
                    )
                account_id = account_cache[acct_lookup]
                if account_id is None:
                    results_by_index[idx] = BatchItemResult(
                        index=idx, status="error", error="Account not found"
                    )
                    continue
                cmd = self._build_txn_cmd(
                    tenant_id=tenant_id,
                    account_id=account_id,
                    payload=item,
                    blind=blind,
                    consortium=consortium,
                )
                prepared.append((idx, cmd))
            except ValidationError as exc:
                results_by_index[idx] = BatchItemResult(index=idx, status="error", error=exc.detail)

        for start in range(0, len(prepared), BATCH_CHUNK_SIZE):
            chunk = prepared[start : start + BATCH_CHUNK_SIZE]
            outcomes = await self.repo.ingest_transactions_chunk([cmd for _, cmd in chunk])
            for (idx, _cmd), (txn_id, outcome) in zip(chunk, outcomes, strict=True):
                if outcome == "conflict":
                    results_by_index[idx] = BatchItemResult(
                        index=idx,
                        status="error",
                        error="txn_ref conflict with different payload",
                    )
                else:
                    results_by_index[idx] = BatchItemResult(index=idx, status=outcome, id=txn_id)

        ordered = [results_by_index[i] for i in range(len(payload.items))]
        created_cnt = sum(1 for r in ordered if r.status == "created")
        dup_cnt = sum(1 for r in ordered if r.status == "duplicate")
        err_cnt = sum(1 for r in ordered if r.status == "error")
        return BatchTransactionResponse(
            results=ordered,
            summary=BatchSummary(
                total=len(ordered),
                created=created_cnt,
                duplicate=dup_cnt,
                error=err_cnt,
            ),
        )


@dataclass
class RiskFeedService:
    """Platform-scoped service for bulk mobile-risk and revoked-mobile feeds."""

    repo: RiskFeedRepository
    settings: Settings
    key_provider: KeyProvider | None = None

    def _consortium(self) -> ConsortiumHasher:
        # Same key source as ingest; otherwise a KMS-backed deployment would hash feed
        # mobiles with different keys and the net_ids would never match.
        if self.key_provider is not None:
            return self.key_provider.get_consortium_hasher()
        return ConsortiumHasher(self.settings.consortium_keys, self.settings.CONSORTIUM_ACTIVE_KID)

    async def upsert_mobile_risk(self, payload: MobileRiskBulkRequest) -> RiskFeedBulkResponse:
        hasher = self._consortium()
        rows = [
            MobileRiskRow(
                net_id=hasher.net_id(IdentifierType.MOBILE, item.mobile)[1],
                level=item.level,
                source=item.source,
                listed_at=item.listed_at,
                expires_at=item.expires_at,
            )
            for item in payload.items
        ]
        count = await self.repo.upsert_mobile_risk(rows)
        return RiskFeedBulkResponse(upserted=count)

    async def upsert_revoked_mobiles(self, payload: RevokedMobileBulkRequest) -> RiskFeedBulkResponse:
        hasher = self._consortium()
        rows = [
            RevokedMobileRow(
                net_id=hasher.net_id(IdentifierType.MOBILE, item.mobile)[1],
                revoked_at=item.revoked_at,
            )
            for item in payload.items
        ]
        count = await self.repo.upsert_revoked_mobiles(rows)
        return RiskFeedBulkResponse(upserted=count)
