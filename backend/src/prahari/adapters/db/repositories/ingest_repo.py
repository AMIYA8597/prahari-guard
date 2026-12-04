"""Postgres SQLAlchemy Core repositories for bank ingestion and platform risk feeds."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import insert, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from prahari.adapters.db import tables
from prahari.adapters.db.uow import platform_tx, tenant_tx
from prahari.core.crypto import constant_time_eq
from prahari.ports.ingest import (
    IngestTransactionCmd,
    InsertLiquidityEventCmd,
    MobileRiskRow,
    RevokedMobileRow,
    UpsertAccountCmd,
    UpsertCustomerCmd,
)


class PostgresIngestRepository:
    """Tenant-scoped SQLAlchemy Core repository for ingestion APIs."""

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def get_tenant_bank_code(self, tenant_id: UUID) -> str | None:
        async with tenant_tx(self._engine, tenant_id) as conn:
            row = (
                await conn.execute(select(tables.tenants.c.bank_code).where(tables.tenants.c.id == tenant_id))
            ).first()
            return str(row.bank_code) if row is not None and row.bank_code else None

    async def upsert_customer(self, cmd: UpsertCustomerCmd) -> tuple[UUID, bool]:
        async with tenant_tx(self._engine, cmd.tenant_id) as conn:
            stmt = (
                pg_insert(tables.customers)
                .values(
                    id=cmd.id,
                    tenant_id=cmd.tenant_id,
                    external_ref=cmd.external_ref,
                    customer_type=cmd.customer_type.value,
                    full_name_enc=cmd.full_name_enc,
                    mobile_enc=cmd.mobile_enc,
                    mobile_bidx=cmd.mobile_bidx,
                    email_enc=cmd.email_enc,
                    birth_year=cmd.birth_year,
                    is_person_with_disability=cmd.is_person_with_disability,
                    preferred_language=cmd.preferred_language.value,
                    kyc_risk_category=cmd.kyc_risk_category.value,
                    kill_switch_on=False,
                    kill_switch_changed_at=None,
                    created_at=cmd.now,
                    updated_at=cmd.now,
                )
                .on_conflict_do_update(
                    index_elements=[tables.customers.c.tenant_id, tables.customers.c.external_ref],
                    set_={
                        "customer_type": cmd.customer_type.value,
                        "full_name_enc": cmd.full_name_enc,
                        "mobile_enc": cmd.mobile_enc,
                        "mobile_bidx": cmd.mobile_bidx,
                        "email_enc": cmd.email_enc,
                        "birth_year": cmd.birth_year,
                        "is_person_with_disability": cmd.is_person_with_disability,
                        "preferred_language": cmd.preferred_language.value,
                        "kyc_risk_category": cmd.kyc_risk_category.value,
                    },
                )
                .returning(tables.customers.c.id, text("(xmax = 0) as inserted"))
            )
            row = (await conn.execute(stmt)).one()
            return UUID(str(row.id)), bool(row.inserted)

    async def find_customer_id(self, tenant_id: UUID, external_ref: str) -> UUID | None:
        async with tenant_tx(self._engine, tenant_id) as conn:
            row = (
                await conn.execute(
                    select(tables.customers.c.id).where(
                        tables.customers.c.tenant_id == tenant_id,
                        tables.customers.c.external_ref == external_ref,
                    )
                )
            ).first()
            return UUID(str(row.id)) if row is not None else None

    async def upsert_account(self, cmd: UpsertAccountCmd) -> tuple[UUID, bool]:
        async with tenant_tx(self._engine, cmd.tenant_id) as conn:
            stmt = (
                pg_insert(tables.accounts)
                .values(
                    id=cmd.id,
                    tenant_id=cmd.tenant_id,
                    customer_id=cmd.customer_id,
                    account_number_enc=cmd.account_number_enc,
                    account_bidx=cmd.account_bidx,
                    ifsc=cmd.ifsc,
                    account_type=cmd.account_type.value,
                    status=cmd.status.value,
                    opened_at=cmd.opened_at,
                    closed_at=cmd.closed_at,
                    declared_profile=cmd.declared_profile,
                    balance_paise=cmd.balance_paise,
                    balance_as_of=cmd.balance_as_of,
                    created_at=cmd.now,
                    updated_at=cmd.now,
                )
                .on_conflict_do_update(
                    index_elements=[tables.accounts.c.tenant_id, tables.accounts.c.account_bidx],
                    set_={
                        "customer_id": cmd.customer_id,
                        "ifsc": cmd.ifsc,
                        "account_type": cmd.account_type.value,
                        "status": cmd.status.value,
                        "closed_at": cmd.closed_at,
                        "declared_profile": cmd.declared_profile,
                        "balance_paise": text(
                            "case when accounts.balance_as_of is null "
                            "or excluded.balance_as_of >= accounts.balance_as_of "
                            "then excluded.balance_paise else accounts.balance_paise end"
                        ),
                        "balance_as_of": text(
                            "case when accounts.balance_as_of is null "
                            "or excluded.balance_as_of >= accounts.balance_as_of "
                            "then excluded.balance_as_of else accounts.balance_as_of end"
                        ),
                    },
                )
                .returning(tables.accounts.c.id, text("(xmax = 0) as inserted"))
            )
            row = (await conn.execute(stmt)).one()
            return UUID(str(row.id)), bool(row.inserted)

    async def find_account_id(self, tenant_id: UUID, account_bidx: bytes) -> UUID | None:
        async with tenant_tx(self._engine, tenant_id) as conn:
            row = (
                await conn.execute(
                    select(tables.accounts.c.id).where(
                        tables.accounts.c.tenant_id == tenant_id,
                        tables.accounts.c.account_bidx == account_bidx,
                    )
                )
            ).first()
            return UUID(str(row.id)) if row is not None else None

    async def upsert_vpa(
        self,
        *,
        tenant_id: UUID,
        vpa_bidx: bytes,
        account_id: UUID,
        net_id: bytes,
        created_at: datetime,
    ) -> None:
        async with tenant_tx(self._engine, tenant_id) as conn:
            stmt = (
                pg_insert(tables.account_vpas)
                .values(
                    tenant_id=tenant_id,
                    vpa_bidx=vpa_bidx,
                    account_id=account_id,
                    net_id=net_id,
                    created_at=created_at,
                )
                .on_conflict_do_update(
                    index_elements=[tables.account_vpas.c.tenant_id, tables.account_vpas.c.vpa_bidx],
                    set_={"account_id": account_id, "net_id": net_id},
                )
            )
            await conn.execute(stmt)

    async def insert_liquidity_event(self, cmd: InsertLiquidityEventCmd) -> UUID:
        async with tenant_tx(self._engine, cmd.tenant_id) as conn:
            await conn.execute(
                insert(tables.liquidity_events).values(
                    id=cmd.id,
                    tenant_id=cmd.tenant_id,
                    customer_id=cmd.customer_id,
                    account_id=cmd.account_id,
                    kind=cmd.kind.value,
                    amount_paise=cmd.amount_paise,
                    occurred_at=cmd.occurred_at,
                    created_at=cmd.created_at,
                )
            )
        return cmd.id

    async def _ingest_one_in_tx(
        self,
        conn: AsyncConnection,
        cmd: IngestTransactionCmd,
    ) -> tuple[UUID, Literal["created", "duplicate", "conflict"]]:
        ref_stmt = (
            pg_insert(tables.transaction_refs)
            .values(
                tenant_id=cmd.tenant_id,
                txn_ref=cmd.txn_ref,
                txn_id=cmd.id,
                occurred_at=cmd.occurred_at,
                payload_hash=cmd.payload_hash,
            )
            .on_conflict_do_nothing(
                index_elements=[tables.transaction_refs.c.tenant_id, tables.transaction_refs.c.txn_ref]
            )
            .returning(tables.transaction_refs.c.txn_id)
        )
        inserted_ref = (await conn.execute(ref_stmt)).first()
        if inserted_ref is None:
            existing = (
                await conn.execute(
                    select(
                        tables.transaction_refs.c.txn_id,
                        tables.transaction_refs.c.payload_hash,
                    ).where(
                        tables.transaction_refs.c.tenant_id == cmd.tenant_id,
                        tables.transaction_refs.c.txn_ref == cmd.txn_ref,
                    )
                )
            ).one()
            if not constant_time_eq(bytes(existing.payload_hash), cmd.payload_hash):
                return UUID(str(existing.txn_id)), "conflict"
            return UUID(str(existing.txn_id)), "duplicate"

        await conn.execute(
            insert(tables.transactions).values(
                id=cmd.id,
                tenant_id=cmd.tenant_id,
                occurred_at=cmd.occurred_at,
                txn_ref=cmd.txn_ref,
                rrn=cmd.rrn,
                rail=cmd.rail.value,
                direction=cmd.direction.value,
                account_id=cmd.account_id,
                counterparty_kind=cmd.counterparty_kind.value if cmd.counterparty_kind else None,
                counterparty_bidx=cmd.counterparty_bidx,
                counterparty_net_id=cmd.counterparty_net_id,
                counterparty_bank_code=cmd.counterparty_bank_code,
                amount_paise=cmd.amount_paise,
                balance_after_paise=cmd.balance_after_paise,
                channel=cmd.channel.value if cmd.channel else None,
                device_bidx=cmd.device_bidx,
                device_net_id=cmd.device_net_id,
                status=cmd.status.value,
                decision_id=cmd.decision_id,
                created_at=cmd.created_at,
            )
        )

        if cmd.balance_after_paise is not None:
            await conn.execute(
                update(tables.accounts)
                .where(
                    tables.accounts.c.tenant_id == cmd.tenant_id,
                    tables.accounts.c.id == cmd.account_id,
                    text("(balance_as_of is null or balance_as_of < :occurred_at)").bindparams(
                        occurred_at=cmd.occurred_at
                    ),
                )
                .values(balance_paise=cmd.balance_after_paise, balance_as_of=cmd.occurred_at)
            )

        await conn.execute(
            insert(tables.outbox).values(
                id=cmd.outbox_id,
                tenant_id=cmd.tenant_id,
                topic="transaction.ingested",
                payload={
                    "txn_id": str(cmd.id),
                    "account_id": str(cmd.account_id),
                    "direction": cmd.direction.value,
                    "amount_paise": cmd.amount_paise,
                },
                occurred_at=cmd.occurred_at,
                published_at=None,
                attempts=0,
            )
        )
        return cmd.id, "created"

    async def ingest_transaction(
        self, cmd: IngestTransactionCmd
    ) -> tuple[UUID, Literal["created", "duplicate", "conflict"]]:
        async with tenant_tx(self._engine, cmd.tenant_id) as conn:
            return await self._ingest_one_in_tx(conn, cmd)

    async def ingest_transactions_chunk(
        self, cmds: list[IngestTransactionCmd]
    ) -> list[tuple[UUID, Literal["created", "duplicate", "conflict"]]]:
        if not cmds:
            return []
        tenant_id = cmds[0].tenant_id
        async with tenant_tx(self._engine, tenant_id) as conn:
            results: list[tuple[UUID, Literal["created", "duplicate", "conflict"]]] = []
            for cmd in cmds:
                results.append(await self._ingest_one_in_tx(conn, cmd))
            return results


class PostgresRiskFeedRepository:
    """Platform-scoped repository for mobile risk and revoked mobile feeds."""

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def upsert_mobile_risk(self, rows: list[MobileRiskRow]) -> int:
        if not rows:
            return 0
        async with platform_tx(self._engine) as conn:
            values = [
                {
                    "net_id": r.net_id,
                    "level": r.level.value,
                    "source": r.source,
                    "listed_at": r.listed_at,
                    "expires_at": r.expires_at,
                }
                for r in rows
            ]
            stmt = pg_insert(tables.mobile_risk).values(values)
            stmt = stmt.on_conflict_do_update(
                index_elements=[tables.mobile_risk.c.net_id],
                set_={
                    "level": stmt.excluded.level,
                    "source": stmt.excluded.source,
                    "listed_at": stmt.excluded.listed_at,
                    "expires_at": stmt.excluded.expires_at,
                },
            )
            await conn.execute(stmt)
        return len(rows)

    async def upsert_revoked_mobiles(self, rows: list[RevokedMobileRow]) -> int:
        if not rows:
            return 0
        async with platform_tx(self._engine) as conn:
            values = [{"net_id": r.net_id, "revoked_at": r.revoked_at} for r in rows]
            stmt = pg_insert(tables.revoked_mobiles).values(values)
            stmt = stmt.on_conflict_do_update(
                index_elements=[tables.revoked_mobiles.c.net_id],
                set_={"revoked_at": stmt.excluded.revoked_at},
            )
            await conn.execute(stmt)
        return len(rows)
