"""Postgres SQLAlchemy Core repository for payments, customer controls, policies, and models."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import and_, insert, or_, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from prahari.adapters.db import tables
from prahari.adapters.db.audit import AuditWriteInput, append_audit_entry
from prahari.adapters.db.uow import platform_tx, tenant_tx
from prahari.core.errors import ConflictError, NotFoundError
from prahari.core.ids import new_id
from prahari.core.pagination import Page, decode_cursor, encode_cursor
from prahari.domain.enums import (
    ActorType,
    DecisionAction,
    NoticeChannel,
    NoticeDeliveryStatus,
    PaymentRail,
    PaymentState,
    PolicyStatus,
)
from prahari.ports.payments import (
    ActorContext,
    CreateDecisionCommand,
    CustomerNotice,
    KillSwitchCmd,
    ModelRecord,
    PayerContext,
    PaymentDecisionRecord,
    PaymentEventRecord,
    PolicyRecord,
    RevokeTrustedContactCmd,
    TransitionDecisionCommand,
    TrustedContactCmd,
    WhitelistPayeeCmd,
)


def _row_to_decision(row: Any) -> PaymentDecisionRecord:
    return PaymentDecisionRecord(
        id=row.id,
        tenant_id=row.tenant_id,
        created_at=row.created_at,
        txn_ref=row.txn_ref,
        payer_account_id=row.payer_account_id,
        payer_customer_id=row.payer_customer_id,
        payee_bidx=bytes(row.payee_bidx),
        payee_net_id=bytes(row.payee_net_id) if row.payee_net_id is not None else None,
        amount_paise=int(row.amount_paise),
        rail=PaymentRail(row.rail),
        action=DecisionAction(row.action),
        obligations=tuple(row.obligations or ()),
        delay_seconds=int(row.delay_seconds) if row.delay_seconds is not None else None,
        reason_codes=tuple(row.reason_codes or ()),
        payer_score=float(row.payer_score),
        payee_score=float(row.payee_score) if row.payee_score is not None else None,
        payer_model=str(row.payer_model),
        payee_model=str(row.payee_model) if row.payee_model is not None else None,
        policy_version=str(row.policy_version),
        policy_hash=str(row.policy_hash),
        feature_schema_version=str(row.feature_schema_version),
        feature_snapshot=dict(row.feature_snapshot or {}),
        degraded=bool(row.degraded),
        server_latency_ms=float(row.server_latency_ms),
        state=PaymentState(row.state),
        state_changed_at=row.state_changed_at,
        release_at=row.release_at,
        confirm_expires_at=row.confirm_expires_at,
        next_deadline_at=row.next_deadline_at,
        version=int(row.version),
    )


def _row_to_policy(row: Any) -> PolicyRecord:
    return PolicyRecord(
        tenant_id=row.tenant_id,
        version=str(row.version),
        content=dict(row.content),
        content_hash=str(row.content_hash),
        status=PolicyStatus(row.status),
        simulation=dict(row.simulation) if row.simulation is not None else None,
        created_by=row.created_by,
        approved_by=row.approved_by,
        created_at=row.created_at,
        activated_at=row.activated_at,
    )


def _row_to_model(row: Any) -> ModelRecord:
    return ModelRecord(
        id=row.id,
        name=str(row.name),
        version=str(row.version),
        kind=str(row.kind),
        format=str(row.format),
        artifact_uri=row.artifact_uri,
        artifact_sha256=row.artifact_sha256,
        feature_schema_version=str(row.feature_schema_version),
        metrics=dict(row.metrics or {}),
        status=str(row.status),
        created_at=row.created_at,
        promoted_at=row.promoted_at,
    )


async def _upsert_payee_edge_on_execution(conn: AsyncConnection, *, decision_row: Any, at: datetime) -> None:
    """Record an executed payment on the payer->payee edge inside the decision transaction.

    `payee_edges` is the durable source for `first_time_payee`, `payee_payment_count`,
    `payee_total_paise` and `new_payees_7d`. A whitelist-created row keeps its
    `first_seen_at` and whitelist columns; only the payment aggregates move.
    """
    stmt = pg_insert(tables.payee_edges).values(
        tenant_id=decision_row.tenant_id,
        payer_account_id=decision_row.payer_account_id,
        payee_bidx=bytes(decision_row.payee_bidx),
        first_seen_at=at,
        last_paid_at=at,
        payment_count=1,
        total_paise=int(decision_row.amount_paise),
        whitelisted_at=None,
        whitelist_effective_at=None,
    )
    await conn.execute(
        stmt.on_conflict_do_update(
            index_elements=[
                tables.payee_edges.c.tenant_id,
                tables.payee_edges.c.payer_account_id,
                tables.payee_edges.c.payee_bidx,
            ],
            set_={
                "last_paid_at": stmt.excluded.last_paid_at,
                "payment_count": tables.payee_edges.c.payment_count + 1,
                "total_paise": tables.payee_edges.c.total_paise + stmt.excluded.total_paise,
            },
        )
    )


class PostgresPaymentsRepository:
    """Tenant-scoped Postgres repository implementing PaymentsRepository."""

    def __init__(self, engine: AsyncEngine, cursor_signing_key: bytes) -> None:
        self._engine = engine
        self._cursor_key = cursor_signing_key

    async def load_payer_context(
        self,
        *,
        tenant_id: UUID,
        account_bidx: bytes,
        customer_external_ref: str,
        now: datetime,
    ) -> PayerContext | None:
        async with tenant_tx(self._engine, tenant_id) as conn:
            row = (
                await conn.execute(
                    select(
                        tables.accounts.c.id.label("account_id"),
                        tables.customers.c.id.label("customer_id"),
                        tables.customers.c.external_ref,
                        tables.customers.c.birth_year,
                        tables.customers.c.is_person_with_disability,
                        tables.customers.c.kill_switch_on,
                        tables.customers.c.preferred_language,
                    )
                    .select_from(
                        tables.accounts.join(
                            tables.customers,
                            and_(
                                tables.customers.c.id == tables.accounts.c.customer_id,
                                tables.customers.c.tenant_id == tables.accounts.c.tenant_id,
                            ),
                        )
                    )
                    .where(
                        tables.accounts.c.tenant_id == tenant_id,
                        tables.accounts.c.account_bidx == account_bidx,
                        tables.customers.c.external_ref == customer_external_ref,
                    )
                    .limit(1)
                )
            ).first()
            if row is None:
                return None

            tc_row = (
                await conn.execute(
                    select(tables.trusted_contacts.c.contact_mobile_bidx)
                    .where(
                        tables.trusted_contacts.c.tenant_id == tenant_id,
                        tables.trusted_contacts.c.customer_id == row.customer_id,
                        tables.trusted_contacts.c.revoked_at.is_(None),
                        tables.trusted_contacts.c.effective_from <= now,
                    )
                    .order_by(tables.trusted_contacts.c.set_at.desc())
                    .limit(1)
                )
            ).first()

            return PayerContext(
                account_id=row.account_id,
                customer_id=row.customer_id,
                customer_external_ref=str(row.external_ref),
                birth_year=int(row.birth_year) if row.birth_year is not None else None,
                is_pwd=bool(row.is_person_with_disability),
                kill_switch_on=bool(row.kill_switch_on),
                preferred_language=str(row.preferred_language),
                has_effective_trusted_contact=(tc_row is not None),
                active_trusted_contact_mobile_bidx=(bytes(tc_row.contact_mobile_bidx) if tc_row else None),
            )

    async def get_decision_ref(
        self,
        *,
        tenant_id: UUID,
        txn_ref: str,
    ) -> tuple[UUID, bytes, dict[str, Any]] | None:
        async with tenant_tx(self._engine, tenant_id) as conn:
            row = (
                await conn.execute(
                    select(
                        tables.payment_decision_refs.c.decision_id,
                        tables.payment_decision_refs.c.request_hash,
                        tables.payment_decision_refs.c.response_body,
                    ).where(
                        tables.payment_decision_refs.c.tenant_id == tenant_id,
                        tables.payment_decision_refs.c.txn_ref == txn_ref,
                    )
                )
            ).first()
            if row is None:
                return None
            return row.decision_id, bytes(row.request_hash), dict(row.response_body)

    async def save_decision_atomic(self, cmd: CreateDecisionCommand) -> tuple[bool, dict[str, Any]]:
        d = cmd.decision
        ev = cmd.initial_event
        async with tenant_tx(self._engine, d.tenant_id) as conn:
            ref_res = await conn.execute(
                pg_insert(tables.payment_decision_refs)
                .values(
                    tenant_id=d.tenant_id,
                    txn_ref=d.txn_ref,
                    decision_id=d.id,
                    created_at=d.created_at,
                    request_hash=cmd.request_hash,
                    response_body=cmd.response_body,
                )
                .on_conflict_do_nothing(
                    index_elements=[
                        tables.payment_decision_refs.c.tenant_id,
                        tables.payment_decision_refs.c.txn_ref,
                    ]
                )
                .returning(tables.payment_decision_refs.c.decision_id)
            )
            inserted = ref_res.first()
            if inserted is None:
                existing = (
                    await conn.execute(
                        select(
                            tables.payment_decision_refs.c.request_hash,
                            tables.payment_decision_refs.c.response_body,
                        ).where(
                            tables.payment_decision_refs.c.tenant_id == d.tenant_id,
                            tables.payment_decision_refs.c.txn_ref == d.txn_ref,
                        )
                    )
                ).first()
                if existing is not None:
                    if bytes(existing.request_hash) != cmd.request_hash:
                        msg = f"txn_ref {d.txn_ref!r} already used with a different payload"
                        raise ConflictError(msg)
                    return False, dict(existing.response_body)

            await conn.execute(
                insert(tables.payment_decisions).values(
                    id=d.id,
                    tenant_id=d.tenant_id,
                    created_at=d.created_at,
                    txn_ref=d.txn_ref,
                    payer_account_id=d.payer_account_id,
                    payer_customer_id=d.payer_customer_id,
                    payee_bidx=d.payee_bidx,
                    payee_net_id=d.payee_net_id,
                    amount_paise=d.amount_paise,
                    rail=d.rail.value,
                    action=d.action.value,
                    obligations=list(d.obligations),
                    delay_seconds=d.delay_seconds,
                    reason_codes=list(d.reason_codes),
                    payer_score=d.payer_score,
                    payee_score=d.payee_score,
                    payer_model=d.payer_model,
                    payee_model=d.payee_model,
                    policy_version=d.policy_version,
                    policy_hash=d.policy_hash,
                    feature_schema_version=d.feature_schema_version,
                    feature_snapshot=d.feature_snapshot,
                    degraded=d.degraded,
                    server_latency_ms=d.server_latency_ms,
                    state=d.state.value,
                    state_changed_at=d.state_changed_at,
                    release_at=d.release_at,
                    confirm_expires_at=d.confirm_expires_at,
                    next_deadline_at=d.next_deadline_at,
                    version=d.version,
                )
            )
            await conn.execute(
                insert(tables.payment_events).values(
                    id=ev.id,
                    tenant_id=ev.tenant_id,
                    decision_id=ev.decision_id,
                    from_state=ev.from_state.value if ev.from_state else None,
                    to_state=ev.to_state.value,
                    event=ev.event,
                    actor_type=ev.actor_type.value,
                    actor_id=ev.actor_id,
                    effective_at=ev.effective_at,
                    recorded_at=ev.recorded_at,
                    details=ev.details,
                )
            )
            for model_id, s_score in cmd.shadow_scores:
                await conn.execute(
                    insert(tables.shadow_scores).values(
                        decision_id=d.id,
                        model_id=model_id,
                        tenant_id=d.tenant_id,
                        score=s_score,
                        created_at=d.created_at,
                    )
                )
            await conn.execute(
                insert(tables.outbox).values(
                    id=new_id(),
                    tenant_id=d.tenant_id,
                    topic="payment.decided",
                    payload={
                        "decision_id": str(d.id),
                        "action": d.action.value,
                        "state": d.state.value,
                        "payer_account_id": str(d.payer_account_id),
                        "amount_paise": d.amount_paise,
                    },
                    occurred_at=d.created_at,
                    published_at=None,
                    attempts=0,
                )
            )
            if cmd.customer_notice is not None and cmd.customer_id is not None:
                await _queue_customer_notice(
                    conn,
                    tenant_id=d.tenant_id,
                    customer_id=cmd.customer_id,
                    notice=cmd.customer_notice,
                    decision_id=d.id,
                )
            await append_audit_entry(
                conn,
                AuditWriteInput(
                    tenant_id=d.tenant_id,
                    occurred_at=d.created_at,
                    actor_type=cmd.audit_actor_type,
                    actor_id=cmd.audit_actor_id,
                    action="payment.scored",
                    entity_type="PAYMENT_DECISION",
                    entity_id=str(d.id),
                    request_id=cmd.request_id,
                    payload={
                        "action": d.action.value,
                        "state": d.state.value,
                        "policy_version": d.policy_version,
                    },
                ),
            )
        return True, cmd.response_body

    async def get_decision(
        self,
        *,
        tenant_id: UUID,
        decision_id: UUID,
    ) -> PaymentDecisionRecord | None:
        async with tenant_tx(self._engine, tenant_id) as conn:
            row = (
                await conn.execute(
                    select(tables.payment_decisions).where(
                        tables.payment_decisions.c.tenant_id == tenant_id,
                        tables.payment_decisions.c.id == decision_id,
                    )
                )
            ).first()
            return _row_to_decision(row) if row is not None else None

    async def list_payment_events(
        self,
        *,
        tenant_id: UUID,
        decision_id: UUID,
    ) -> list[PaymentEventRecord]:
        async with tenant_tx(self._engine, tenant_id) as conn:
            rows = (
                await conn.execute(
                    select(tables.payment_events)
                    .where(
                        tables.payment_events.c.tenant_id == tenant_id,
                        tables.payment_events.c.decision_id == decision_id,
                    )
                    .order_by(tables.payment_events.c.recorded_at.asc(), tables.payment_events.c.id.asc())
                )
            ).all()
            return [
                PaymentEventRecord(
                    id=r.id,
                    tenant_id=r.tenant_id,
                    decision_id=r.decision_id,
                    from_state=PaymentState(r.from_state) if r.from_state else None,
                    to_state=PaymentState(r.to_state),
                    event=str(r.event),
                    actor_type=ActorType(r.actor_type),
                    actor_id=str(r.actor_id),
                    effective_at=r.effective_at,
                    recorded_at=r.recorded_at,
                    details=dict(r.details or {}),
                )
                for r in rows
            ]

    async def get_active_trusted_contact_bidx(
        self,
        *,
        tenant_id: UUID,
        customer_id: UUID,
        now: datetime,
    ) -> bytes | None:
        async with tenant_tx(self._engine, tenant_id) as conn:
            row = (
                await conn.execute(
                    select(tables.trusted_contacts.c.contact_mobile_bidx)
                    .where(
                        tables.trusted_contacts.c.tenant_id == tenant_id,
                        tables.trusted_contacts.c.customer_id == customer_id,
                        tables.trusted_contacts.c.revoked_at.is_(None),
                        tables.trusted_contacts.c.effective_from <= now,
                    )
                    .order_by(tables.trusted_contacts.c.set_at.desc())
                    .limit(1)
                )
            ).first()
            return bytes(row.contact_mobile_bidx) if row is not None else None

    async def list_decisions(
        self,
        *,
        tenant_id: UUID,
        state: PaymentState | None,
        limit: int,
        cursor: str | None,
    ) -> Page[PaymentDecisionRecord]:
        stmt = select(tables.payment_decisions).where(tables.payment_decisions.c.tenant_id == tenant_id)
        if state is not None:
            stmt = stmt.where(tables.payment_decisions.c.state == state.value)
        if cursor is not None:
            pos_created_at, pos_id = decode_cursor(cursor, self._cursor_key)
            stmt = stmt.where(
                tuple_(tables.payment_decisions.c.created_at, tables.payment_decisions.c.id)
                < tuple_(pos_created_at, pos_id)
            )
        stmt = stmt.order_by(
            tables.payment_decisions.c.created_at.desc(),
            tables.payment_decisions.c.id.desc(),
        ).limit(limit + 1)

        async with tenant_tx(self._engine, tenant_id) as conn:
            rows = list((await conn.execute(stmt)).all())

        has_more = len(rows) > limit
        sliced = [_row_to_decision(r) for r in rows[:limit]]
        next_cur = (
            encode_cursor(sliced[-1].created_at, sliced[-1].id, self._cursor_key)
            if has_more and sliced
            else None
        )
        return Page(items=sliced, next_cursor=next_cur, has_more=has_more)

    async def transition_decision(self, cmd: TransitionDecisionCommand) -> PaymentDecisionRecord:
        ev = cmd.event_record
        async with tenant_tx(self._engine, cmd.tenant_id) as conn:
            updated = (
                await conn.execute(
                    update(tables.payment_decisions)
                    .where(
                        tables.payment_decisions.c.tenant_id == cmd.tenant_id,
                        tables.payment_decisions.c.id == cmd.decision_id,
                        tables.payment_decisions.c.version == cmd.expected_version,
                    )
                    .values(
                        state=cmd.to_state.value,
                        state_changed_at=cmd.state_changed_at,
                        release_at=cmd.release_at,
                        confirm_expires_at=cmd.confirm_expires_at,
                        next_deadline_at=cmd.next_deadline_at,
                        version=cmd.expected_version + 1,
                    )
                    .returning(tables.payment_decisions)
                )
            ).first()
            if updated is None:
                msg = f"Concurrent update conflict for payment decision {cmd.decision_id}"
                raise ConflictError(msg)

            if cmd.to_state is PaymentState.EXECUTED:
                await _upsert_payee_edge_on_execution(conn, decision_row=updated, at=cmd.state_changed_at)

            await conn.execute(
                insert(tables.payment_events).values(
                    id=ev.id,
                    tenant_id=ev.tenant_id,
                    decision_id=ev.decision_id,
                    from_state=ev.from_state.value if ev.from_state else None,
                    to_state=ev.to_state.value,
                    event=ev.event,
                    actor_type=ev.actor_type.value,
                    actor_id=ev.actor_id,
                    effective_at=ev.effective_at,
                    recorded_at=ev.recorded_at,
                    details=ev.details,
                )
            )
            if cmd.outbox_topic:
                await conn.execute(
                    insert(tables.outbox).values(
                        id=new_id(),
                        tenant_id=cmd.tenant_id,
                        topic=cmd.outbox_topic,
                        payload=cmd.outbox_payload,
                        occurred_at=cmd.state_changed_at,
                        published_at=None,
                        attempts=0,
                    )
                )
            await append_audit_entry(
                conn,
                AuditWriteInput(
                    tenant_id=cmd.tenant_id,
                    occurred_at=cmd.state_changed_at,
                    actor_type=ev.actor_type,
                    actor_id=ev.actor_id,
                    action=f"payment.{ev.event}",
                    entity_type="PAYMENT_DECISION",
                    entity_id=str(cmd.decision_id),
                    request_id=cmd.request_id,
                    payload={
                        "from": ev.from_state.value if ev.from_state else None,
                        "to": cmd.to_state.value,
                    },
                ),
            )
            return _row_to_decision(updated)

    async def find_customer_id_by_ref(self, *, tenant_id: UUID, external_ref: str) -> UUID | None:
        async with tenant_tx(self._engine, tenant_id) as conn:
            row = (
                await conn.execute(
                    select(tables.customers.c.id).where(
                        tables.customers.c.tenant_id == tenant_id,
                        tables.customers.c.external_ref == external_ref,
                    )
                )
            ).first()
            return row.id if row is not None else None

    async def get_customer_language(self, *, tenant_id: UUID, customer_id: UUID) -> str:
        async with tenant_tx(self._engine, tenant_id) as conn:
            lang = (
                await conn.execute(
                    select(tables.customers.c.preferred_language).where(
                        tables.customers.c.tenant_id == tenant_id,
                        tables.customers.c.id == customer_id,
                    )
                )
            ).scalar_one_or_none()
        return str(lang) if lang else "en"

    async def set_kill_switch(self, cmd: KillSwitchCmd) -> None:
        actor = cmd.actor
        async with tenant_tx(self._engine, actor.tenant_id) as conn:
            res = await conn.execute(
                update(tables.customers)
                .where(
                    tables.customers.c.tenant_id == actor.tenant_id,
                    tables.customers.c.id == cmd.customer_id,
                )
                .values(
                    kill_switch_on=cmd.kill_switch_on,
                    kill_switch_changed_at=cmd.changed_at,
                    updated_at=cmd.changed_at,
                )
            )
            if (res.rowcount or 0) == 0:
                msg = "Customer not found"
                raise NotFoundError(msg)
            await append_audit_entry(
                conn,
                AuditWriteInput(
                    tenant_id=actor.tenant_id,
                    occurred_at=cmd.changed_at,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="customer.kill_switch",
                    entity_type="CUSTOMER",
                    entity_id=str(cmd.customer_id),
                    request_id=actor.request_id,
                    payload={"kill_switch_on": cmd.kill_switch_on},
                ),
            )
            if cmd.notice is not None:
                await _queue_customer_notice(
                    conn, tenant_id=actor.tenant_id, customer_id=cmd.customer_id, notice=cmd.notice
                )

    async def upsert_trusted_contact(self, cmd: TrustedContactCmd) -> UUID:
        actor = cmd.actor
        tc_id = new_id()
        async with tenant_tx(self._engine, actor.tenant_id) as conn:
            await conn.execute(
                update(tables.trusted_contacts)
                .where(
                    tables.trusted_contacts.c.tenant_id == actor.tenant_id,
                    tables.trusted_contacts.c.customer_id == cmd.customer_id,
                    tables.trusted_contacts.c.revoked_at.is_(None),
                )
                .values(revoked_at=cmd.set_at)
            )
            await conn.execute(
                insert(tables.trusted_contacts).values(
                    id=tc_id,
                    tenant_id=actor.tenant_id,
                    customer_id=cmd.customer_id,
                    contact_name_enc=cmd.contact_name_enc,
                    contact_mobile_enc=cmd.contact_mobile_enc,
                    contact_mobile_bidx=cmd.contact_mobile_bidx,
                    set_at=cmd.set_at,
                    effective_from=cmd.effective_from,
                    revoked_at=None,
                )
            )
            await append_audit_entry(
                conn,
                AuditWriteInput(
                    tenant_id=actor.tenant_id,
                    occurred_at=cmd.set_at,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="customer.trusted_contact_set",
                    entity_type="TRUSTED_CONTACT",
                    entity_id=str(tc_id),
                    request_id=actor.request_id,
                    payload={
                        "customer_id": str(cmd.customer_id),
                        "effective_from": cmd.effective_from.isoformat(),
                    },
                ),
            )
            if cmd.notice is not None:
                await _queue_customer_notice(
                    conn, tenant_id=actor.tenant_id, customer_id=cmd.customer_id, notice=cmd.notice
                )
        return tc_id

    async def revoke_trusted_contact(self, cmd: RevokeTrustedContactCmd) -> bool:
        actor = cmd.actor
        async with tenant_tx(self._engine, actor.tenant_id) as conn:
            res = await conn.execute(
                update(tables.trusted_contacts)
                .where(
                    tables.trusted_contacts.c.tenant_id == actor.tenant_id,
                    tables.trusted_contacts.c.customer_id == cmd.customer_id,
                    tables.trusted_contacts.c.revoked_at.is_(None),
                )
                .values(revoked_at=cmd.revoked_at)
            )
            changed = (res.rowcount or 0) > 0
            if changed:
                await append_audit_entry(
                    conn,
                    AuditWriteInput(
                        tenant_id=actor.tenant_id,
                        occurred_at=cmd.revoked_at,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        action="customer.trusted_contact_revoked",
                        entity_type="CUSTOMER",
                        entity_id=str(cmd.customer_id),
                        request_id=actor.request_id,
                        payload={},
                    ),
                )
                if cmd.notice is not None:
                    await _queue_customer_notice(
                        conn, tenant_id=actor.tenant_id, customer_id=cmd.customer_id, notice=cmd.notice
                    )
            return changed

    async def whitelist_payee(self, cmd: WhitelistPayeeCmd) -> None:
        actor = cmd.actor
        async with tenant_tx(self._engine, actor.tenant_id) as conn:
            stmt = (
                pg_insert(tables.payee_edges)
                .values(
                    tenant_id=actor.tenant_id,
                    payer_account_id=cmd.payer_account_id,
                    payee_bidx=cmd.payee_bidx,
                    first_seen_at=cmd.whitelisted_at,
                    last_paid_at=None,
                    payment_count=0,
                    total_paise=0,
                    whitelisted_at=cmd.whitelisted_at,
                    whitelist_effective_at=cmd.whitelist_effective_at,
                )
                .on_conflict_do_update(
                    index_elements=[
                        tables.payee_edges.c.tenant_id,
                        tables.payee_edges.c.payer_account_id,
                        tables.payee_edges.c.payee_bidx,
                    ],
                    set_={
                        "whitelisted_at": cmd.whitelisted_at,
                        "whitelist_effective_at": cmd.whitelist_effective_at,
                    },
                )
            )
            await conn.execute(stmt)
            await append_audit_entry(
                conn,
                AuditWriteInput(
                    tenant_id=actor.tenant_id,
                    occurred_at=cmd.whitelisted_at,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="payee.whitelisted",
                    entity_type="ACCOUNT",
                    entity_id=str(cmd.payer_account_id),
                    request_id=actor.request_id,
                    payload={"whitelist_effective_at": cmd.whitelist_effective_at.isoformat()},
                ),
            )

    async def list_policies(self, *, tenant_id: UUID) -> list[PolicyRecord]:
        async with tenant_tx(self._engine, tenant_id) as conn:
            rows = (
                await conn.execute(
                    select(tables.policies)
                    .where(tables.policies.c.tenant_id == tenant_id)
                    .order_by(tables.policies.c.created_at.desc())
                )
            ).all()
            return [_row_to_policy(r) for r in rows]

    async def get_active_and_shadow_policies(
        self,
        *,
        tenant_id: UUID,
    ) -> tuple[PolicyRecord | None, PolicyRecord | None]:
        async with tenant_tx(self._engine, tenant_id) as conn:
            rows = (
                await conn.execute(
                    select(tables.policies).where(
                        tables.policies.c.tenant_id == tenant_id,
                        or_(
                            tables.policies.c.status == PolicyStatus.ACTIVE.value,
                            tables.policies.c.status == PolicyStatus.SHADOW.value,
                        ),
                    )
                )
            ).all()
            active = next((_row_to_policy(r) for r in rows if r.status == PolicyStatus.ACTIVE.value), None)
            shadow = next((_row_to_policy(r) for r in rows if r.status == PolicyStatus.SHADOW.value), None)
            return active, shadow

    async def get_policy(self, *, tenant_id: UUID, version: str) -> PolicyRecord | None:
        async with tenant_tx(self._engine, tenant_id) as conn:
            row = (
                await conn.execute(
                    select(tables.policies).where(
                        tables.policies.c.tenant_id == tenant_id,
                        tables.policies.c.version == version,
                    )
                )
            ).first()
            return _row_to_policy(row) if row is not None else None

    async def upsert_policy(self, record: PolicyRecord, *, actor: ActorContext, at: datetime) -> PolicyRecord:
        async with tenant_tx(self._engine, record.tenant_id) as conn:
            stmt = (
                pg_insert(tables.policies)
                .values(
                    tenant_id=record.tenant_id,
                    version=record.version,
                    content=record.content,
                    content_hash=record.content_hash,
                    status=record.status.value,
                    simulation=record.simulation,
                    created_by=record.created_by,
                    approved_by=record.approved_by,
                    created_at=record.created_at,
                    activated_at=record.activated_at,
                )
                .on_conflict_do_update(
                    index_elements=[tables.policies.c.tenant_id, tables.policies.c.version],
                    set_={
                        "content": record.content,
                        "content_hash": record.content_hash,
                        "status": record.status.value,
                        "simulation": record.simulation,
                    },
                    # Only a DRAFT may be overwritten: without this guard a version activated
                    # after the service's check would be rewritten in place and demoted.
                    where=tables.policies.c.status == PolicyStatus.DRAFT.value,
                )
                .returning(tables.policies.c.version)
            )
            if (await conn.execute(stmt)).first() is None:
                msg = f"Policy version {record.version} is no longer a draft"
                raise ConflictError(msg)
            await _audit_policy(conn, record, actor=actor, action="policy.draft_saved", at=at)
        return record

    async def update_policy(
        self,
        record: PolicyRecord,
        *,
        actor: ActorContext,
        action: str,
        at: datetime,
        expected: PolicyRecord | None = None,
    ) -> PolicyRecord:
        async with tenant_tx(self._engine, record.tenant_id) as conn:
            if expected is not None:
                # Compare-and-set on the state the caller validated: lock the row and fail if a
                # concurrent lifecycle action changed its status or approver since that read.
                cur = (
                    await conn.execute(
                        select(tables.policies.c.status, tables.policies.c.approved_by)
                        .where(
                            tables.policies.c.tenant_id == record.tenant_id,
                            tables.policies.c.version == record.version,
                        )
                        .with_for_update()
                    )
                ).first()
                if (
                    cur is None
                    or cur.status != expected.status.value
                    or cur.approved_by != expected.approved_by
                ):
                    msg = f"Policy {record.version} changed concurrently; reload and retry"
                    raise ConflictError(msg)
            if record.status is PolicyStatus.ACTIVE:
                await conn.execute(
                    update(tables.policies)
                    .where(
                        tables.policies.c.tenant_id == record.tenant_id,
                        tables.policies.c.status == PolicyStatus.ACTIVE.value,
                        tables.policies.c.version != record.version,
                    )
                    .values(status=PolicyStatus.RETIRED.value)
                )
            elif record.status is PolicyStatus.SHADOW:
                await conn.execute(
                    update(tables.policies)
                    .where(
                        tables.policies.c.tenant_id == record.tenant_id,
                        tables.policies.c.status == PolicyStatus.SHADOW.value,
                        tables.policies.c.version != record.version,
                    )
                    .values(status=PolicyStatus.RETIRED.value)
                )
            await conn.execute(
                update(tables.policies)
                .where(
                    tables.policies.c.tenant_id == record.tenant_id,
                    tables.policies.c.version == record.version,
                )
                .values(
                    status=record.status.value,
                    simulation=record.simulation,
                    approved_by=record.approved_by,
                    activated_at=record.activated_at,
                )
            )
            await _audit_policy(conn, record, actor=actor, action=action, at=at)
        return record

    async def list_recent_decision_snapshots(
        self,
        *,
        tenant_id: UUID,
        limit: int = 200,
    ) -> list[PaymentDecisionRecord]:
        async with tenant_tx(self._engine, tenant_id) as conn:
            rows = (
                await conn.execute(
                    select(tables.payment_decisions)
                    .where(tables.payment_decisions.c.tenant_id == tenant_id)
                    .order_by(tables.payment_decisions.c.created_at.desc())
                    .limit(limit)
                )
            ).all()
            return [_row_to_decision(r) for r in rows]

    async def list_models(self) -> list[ModelRecord]:
        async with platform_tx(self._engine) as conn:
            rows = (
                await conn.execute(select(tables.models).order_by(tables.models.c.created_at.desc()))
            ).all()
            return [_row_to_model(r) for r in rows]

    async def create_model(self, model: ModelRecord, *, actor: ActorContext) -> ModelRecord:
        async with platform_tx(self._engine) as conn:
            await conn.execute(
                insert(tables.models).values(
                    id=model.id,
                    name=model.name,
                    version=model.version,
                    kind=model.kind,
                    format=model.format,
                    artifact_uri=model.artifact_uri,
                    artifact_sha256=model.artifact_sha256,
                    feature_schema_version=model.feature_schema_version,
                    metrics=model.metrics,
                    status=model.status,
                    created_at=model.created_at,
                    promoted_at=model.promoted_at,
                )
            )
            await _audit_model(conn, model, actor=actor, action="model.registered", at=model.created_at)
        return model

    async def get_model(self, model_id: UUID) -> ModelRecord | None:
        async with platform_tx(self._engine) as conn:
            row = (await conn.execute(select(tables.models).where(tables.models.c.id == model_id))).first()
            return _row_to_model(row) if row is not None else None

    async def promote_model(
        self, *, model_id: UUID, promoted_at: datetime, actor: ActorContext
    ) -> ModelRecord:
        async with platform_tx(self._engine) as conn:
            row = (await conn.execute(select(tables.models).where(tables.models.c.id == model_id))).first()
            if row is None:
                msg = "Model not found"
                raise NotFoundError(msg)
            await conn.execute(
                update(tables.models)
                .where(tables.models.c.kind == row.kind, tables.models.c.status == "CHAMPION")
                .values(status="RETIRED")
            )
            updated = (
                await conn.execute(
                    update(tables.models)
                    .where(tables.models.c.id == model_id)
                    .values(status="CHAMPION", promoted_at=promoted_at)
                    .returning(tables.models)
                )
            ).first()
            if updated is None:
                msg = "Model not found"
                raise NotFoundError(msg)
            promoted = _row_to_model(updated)
            await _audit_model(conn, promoted, actor=actor, action="model.promoted", at=promoted_at)
            return promoted


async def _audit_policy(
    conn: Any, record: PolicyRecord, *, actor: ActorContext, action: str, at: datetime
) -> None:
    """Append the policy lifecycle audit entry inside the caller's transaction (R20)."""
    await append_audit_entry(
        conn,
        AuditWriteInput(
            tenant_id=record.tenant_id,
            occurred_at=at,
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action=action,
            entity_type="POLICY",
            entity_id=record.version,
            request_id=actor.request_id,
            payload={
                "status": record.status.value,
                "content_hash": record.content_hash,
                "simulation": record.simulation,
            },
        ),
    )


async def _audit_model(
    conn: Any, model: ModelRecord, *, actor: ActorContext, action: str, at: datetime
) -> None:
    """Append a platform-scope model registry audit entry inside the caller's transaction (R20)."""
    await append_audit_entry(
        conn,
        AuditWriteInput(
            tenant_id=None,
            occurred_at=at,
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action=action,
            entity_type="MODEL",
            entity_id=str(model.id),
            request_id=actor.request_id,
            payload={
                "name": model.name,
                "version": model.version,
                "kind": model.kind,
                "status": model.status,
                "artifact_sha256": model.artifact_sha256,
            },
        ),
    )


async def _queue_customer_notice(
    conn: AsyncConnection,
    *,
    tenant_id: UUID,
    customer_id: UUID,
    notice: CustomerNotice,
    decision_id: UUID | None = None,
) -> UUID:
    """Insert a customer notice and its `customer.notice_due` outbox event in the caller's tx (R19)."""
    notice_id = new_id()
    await conn.execute(
        insert(tables.notices).values(
            id=notice_id,
            tenant_id=tenant_id,
            customer_id=customer_id,
            hold_id=None,
            decision_id=decision_id,
            template_id=notice.template_id,
            template_version=notice.template_version,
            template_sha256=notice.template_sha256,
            language=notice.language,
            channel=NoticeChannel.IN_APP.value,
            rendered_body_enc=notice.body_enc,
            due_at=notice.due_at,
            sent_at=None,
            delivery_status=NoticeDeliveryStatus.QUEUED.value,
            created_at=notice.due_at,
        )
    )
    await conn.execute(
        insert(tables.outbox).values(
            id=new_id(),
            tenant_id=tenant_id,
            topic="customer.notice_due",
            payload={"notice_id": str(notice_id), "template_id": notice.template_id},
            occurred_at=notice.due_at,
            attempts=0,
        )
    )
    return notice_id
