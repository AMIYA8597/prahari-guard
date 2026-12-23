"""Postgres SQLAlchemy Core implementation of HoldsRepository and SOP deadline sweepers."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import and_, func, insert, select, tuple_, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from prahari.adapters.config_files import default_sop_config
from prahari.adapters.db import tables
from prahari.adapters.db.audit import AuditWriteInput, append_audit_entry
from prahari.adapters.db.uow import platform_tx, tenant_tx
from prahari.adapters.notify.notices import HoldNoticeRenderInput, NoticeRenderer, render_hold_notice
from prahari.core.crypto import AesGcmKeyring
from prahari.core.errors import ConflictError, NotFoundError, SopViolationError
from prahari.core.ids import new_id
from prahari.core.metrics import HOLDS_ACTIVE, SOP_BREACHES_TOTAL, SWEEPER_LAG_SECONDS
from prahari.core.pagination import Page, decode_cursor, encode_cursor
from prahari.core.timeutil import deadline, ensure_utc, notice_due
from prahari.domain.enums import (
    AccountStatus,
    AccountType,
    ActorType,
    HoldBasis,
    HoldDecision,
    HoldScope,
    HoldState,
    NoticeChannel,
    NoticeDeliveryStatus,
    SopBreachKind,
    StrReportStatus,
    TenantKind,
)
from prahari.domain.holds import (
    ACTIVE_HOLD_STATES,
    HoldEligibilityInput,
    HoldView,
    compute_activation_deadlines,
    compute_auto_release_at,
    compute_effective_amount_paise,
    compute_explanation_intake,
    compute_next_deadline,
    validate_decision,
    validate_first_approval,
    validate_lea_instruction,
    validate_rejection,
    validate_second_approval,
)
from prahari.domain.sop_config import SopConfig
from prahari.ports.holds import (
    ApplyLeaInstructionCmd,
    ApproveHoldCmd,
    DecideHoldCmd,
    HoldActor,
    HoldEventRecord,
    HoldRecord,
    NoticeRecord,
    ProposeHoldCmd,
    RecordExplanationCmd,
    RejectHoldCmd,
    SopBreachRecord,
    SopMisReport,
)

_LOG = structlog.get_logger(__name__)


@dataclass(frozen=True, slots=True)
class _HoldNoticeDeps:
    conn: AsyncConnection
    keyring: AesGcmKeyring
    renderer: NoticeRenderer


@dataclass(frozen=True, slots=True)
class _AuditCtx:
    conn: AsyncConnection
    actor: HoldActor
    at: datetime


@dataclass(frozen=True, slots=True)
class _QueueNoticeCmd:
    hold_row: Any
    template_id: str
    due_at: datetime
    is_decision: bool
    at: datetime
    authority: str = ""
    reference_no: str = ""


@dataclass(frozen=True, slots=True)
class _ActivateHoldCmd:
    cfg: SopConfig
    cur: Any
    actor: HoldActor
    first_approver: UUID | None
    second_approver: UUID | None
    at: datetime


@dataclass(frozen=True, slots=True)
class _BreachCmd:
    tenant_id: UUID
    hold_id: UUID | None
    kind: SopBreachKind
    due_at: datetime
    detected_at: datetime
    details: dict[str, Any]


@dataclass(frozen=True, slots=True)
class _HoldEventCmd:
    hold_id: UUID
    from_state: str | None
    to_state: str
    event: str
    details: dict[str, Any]


class PostgresHoldsRepository:
    """SQLAlchemy Core repository for RBI SOP temporary debit holds, notices, and MIS."""

    def __init__(
        self,
        *,
        engine: AsyncEngine,
        keyring: AesGcmKeyring,
        cursor_signing_key: bytes,
        sop_config: SopConfig | None = None,
        notice_renderer: NoticeRenderer | None = None,
    ) -> None:
        self._engine = engine
        self._keyring = keyring
        self._cursor_key = cursor_signing_key
        self._cfg = sop_config or default_sop_config()
        self._renderer = notice_renderer or NoticeRenderer()

    async def propose_hold(self, cmd: ProposeHoldCmd) -> HoldRecord:
        at = ensure_utc(cmd.at)
        async with tenant_tx(self._engine, cmd.actor.tenant_id) as conn:
            acct = (
                await conn.execute(
                    select(tables.accounts)
                    .where(
                        tables.accounts.c.tenant_id == cmd.actor.tenant_id,
                        tables.accounts.c.id == cmd.account_id,
                    )
                    # Serialises concurrent proposals on one account so the I-09 check below
                    # cannot be passed twice (the partial unique index is the backstop).
                    .with_for_update()
                )
            ).first()
            if acct is None:
                msg = "Account not found"
                raise NotFoundError(msg)

            existing_acct_hold = (
                await conn.execute(
                    select(tables.holds.c.id).where(
                        tables.holds.c.tenant_id == cmd.actor.tenant_id,
                        tables.holds.c.account_id == cmd.account_id,
                        tables.holds.c.scope == HoldScope.ACCOUNT.value,
                        tables.holds.c.state.notin_(
                            [
                                HoldState.REJECTED_PROPOSAL.value,
                                HoldState.RELEASED.value,
                                HoldState.AUTO_RELEASED.value,
                            ]
                        ),
                    )
                )
            ).first()
            effective_amt = compute_effective_amount_paise(
                HoldEligibilityInput(
                    scope=cmd.scope,
                    requested_amount_paise=cmd.amount_paise,
                    account_balance_paise=int(acct.balance_paise),
                    account_type=AccountType(acct.account_type),
                    account_status=AccountStatus(acct.status),
                    justification=cmd.justification,
                    existing_active_account_hold=existing_acct_hold is not None,
                ),
                self._cfg,
            )

            hold_id = new_id()
            try:
                await conn.execute(
                    insert(tables.holds).values(
                        id=hold_id,
                        tenant_id=cmd.actor.tenant_id,
                        case_id=cmd.case_id,
                        account_id=cmd.account_id,
                        scope=cmd.scope.value,
                        amount_paise=effective_amt,
                        basis=cmd.basis.value,
                        linked_txn_refs=list(cmd.linked_txn_refs),
                        reason_codes=list(cmd.reason_codes),
                        justification=cmd.justification,
                        state=HoldState.PROPOSED.value,
                        sop_version=self._cfg.sop_version,
                        proposed_by=cmd.actor.actor_id,
                        proposed_at=at,
                        version=1,
                        created_at=at,
                        updated_at=at,
                    )
                )
            except IntegrityError as exc:
                if "holds_one_open_account_hold" in str(exc.orig):
                    msg = "Account already has an open account-level hold"
                    raise ConflictError(msg) from exc
                raise
            await _record_event_and_audit(
                ctx=_AuditCtx(conn=conn, actor=cmd.actor, at=at),
                ev=_HoldEventCmd(
                    hold_id=hold_id,
                    from_state=None,
                    to_state=HoldState.PROPOSED.value,
                    event="hold.proposed",
                    details={"scope": cmd.scope.value, "effective_amount_paise": effective_amt},
                ),
            )
            row = (await conn.execute(select(tables.holds).where(tables.holds.c.id == hold_id))).one()
            return _row_to_hold(row)

    async def approve_hold(self, cmd: ApproveHoldCmd) -> tuple[HoldRecord, list[NoticeRecord]]:
        at = ensure_utc(cmd.at)
        approver_uuid = _require_user_uuid(cmd.actor)
        async with tenant_tx(self._engine, cmd.actor.tenant_id) as conn:
            cur = await _load_hold_or_404(conn, tenant_id=cmd.actor.tenant_id, hold_id=cmd.hold_id)
            if cur.version != cmd.expected_version:
                msg = "Hold version conflict"
                raise ConflictError(msg)
            view = await _load_view(conn, cur)
            target = validate_first_approval(view, approver_id=approver_uuid)

            if target is HoldState.PENDING_SECOND_APPROVAL:
                upd = (
                    await conn.execute(
                        update(tables.holds)
                        .where(
                            tables.holds.c.id == cmd.hold_id,
                            tables.holds.c.tenant_id == cmd.actor.tenant_id,
                            tables.holds.c.version == cmd.expected_version,
                        )
                        .values(
                            state=target.value,
                            approved_by=approver_uuid,
                            approved_at=at,
                            version=cur.version + 1,
                        )
                        .returning(tables.holds)
                    )
                ).first()
                if upd is None:
                    msg = "Hold concurrent modification conflict"
                    raise ConflictError(msg)
                await _record_event_and_audit(
                    ctx=_AuditCtx(conn=conn, actor=cmd.actor, at=at),
                    ev=_HoldEventCmd(
                        hold_id=cmd.hold_id,
                        from_state=cur.state,
                        to_state=target.value,
                        event="hold.first_approved",
                        details={"scope": cur.scope},
                    ),
                )
                return _row_to_hold(upd), []

            return await _activate_hold(
                deps=_HoldNoticeDeps(conn=conn, keyring=self._keyring, renderer=self._renderer),
                cmd=_ActivateHoldCmd(
                    cfg=self._cfg,
                    cur=cur,
                    actor=cmd.actor,
                    first_approver=approver_uuid,
                    second_approver=None,
                    at=at,
                ),
            )

    async def second_approve_hold(self, cmd: ApproveHoldCmd) -> tuple[HoldRecord, list[NoticeRecord]]:
        at = ensure_utc(cmd.at)
        approver_uuid = _require_user_uuid(cmd.actor)
        async with tenant_tx(self._engine, cmd.actor.tenant_id) as conn:
            cur = await _load_hold_or_404(conn, tenant_id=cmd.actor.tenant_id, hold_id=cmd.hold_id)
            if cur.version != cmd.expected_version:
                msg = "Hold version conflict"
                raise ConflictError(msg)
            view = await _load_view(conn, cur)
            validate_second_approval(
                view,
                second_approver_id=approver_uuid,
                roles=cmd.actor.roles,
                cfg=self._cfg,
            )
            return await _activate_hold(
                deps=_HoldNoticeDeps(conn=conn, keyring=self._keyring, renderer=self._renderer),
                cmd=_ActivateHoldCmd(
                    cfg=self._cfg,
                    cur=cur,
                    actor=cmd.actor,
                    first_approver=cur.approved_by,
                    second_approver=approver_uuid,
                    at=at,
                ),
            )

    async def reject_hold(self, cmd: RejectHoldCmd) -> HoldRecord:
        at = ensure_utc(cmd.at)
        async with tenant_tx(self._engine, cmd.actor.tenant_id) as conn:
            cur = await _load_hold_or_404(conn, tenant_id=cmd.actor.tenant_id, hold_id=cmd.hold_id)
            if cur.version != cmd.expected_version:
                msg = "Hold version conflict"
                raise ConflictError(msg)
            target = validate_rejection(await _load_view(conn, cur))
            upd = (
                await conn.execute(
                    update(tables.holds)
                    .where(
                        tables.holds.c.id == cmd.hold_id,
                        tables.holds.c.tenant_id == cmd.actor.tenant_id,
                        tables.holds.c.version == cmd.expected_version,
                    )
                    .values(
                        state=target.value,
                        release_reason=cmd.reason,
                        released_at=at,
                        next_deadline_at=None,
                        next_deadline_kind=None,
                        version=cur.version + 1,
                    )
                    .returning(tables.holds)
                )
            ).first()
            if upd is None:
                msg = "Hold concurrent modification conflict"
                raise ConflictError(msg)
            await _record_event_and_audit(
                ctx=_AuditCtx(conn=conn, actor=cmd.actor, at=at),
                ev=_HoldEventCmd(
                    hold_id=cmd.hold_id,
                    from_state=cur.state,
                    to_state=target.value,
                    event="hold.rejected",
                    details={"reason": cmd.reason},
                ),
            )
            return _row_to_hold(upd)

    async def record_explanation(self, cmd: RecordExplanationCmd) -> tuple[HoldRecord, bool]:
        at = ensure_utc(cmd.at)
        async with tenant_tx(self._engine, cmd.actor.tenant_id) as conn:
            cur = await _load_hold_or_404(conn, tenant_id=cmd.actor.tenant_id, hold_id=cmd.hold_id)
            view = await _load_view(conn, cur)
            target, is_late, new_dec_due = compute_explanation_intake(view, received_at=at, cfg=self._cfg)
            exp_id = new_id()
            aad = str(cmd.actor.tenant_id).encode("utf-8")
            await conn.execute(
                insert(tables.hold_explanations).values(
                    id=exp_id,
                    tenant_id=cmd.actor.tenant_id,
                    hold_id=cmd.hold_id,
                    received_at=at,
                    channel=cmd.channel.value,
                    text_enc=self._keyring.encrypt(cmd.text, aad=aad),
                    document_refs=list(cmd.document_refs),
                    late=is_late,
                )
            )
            updated_view = HoldView(
                **{
                    **_view_dict(view),
                    "state": target,
                    "explanation_received_at": at,
                    "decision_due_at": new_dec_due,
                }
            )
            nxt = compute_next_deadline(updated_view)
            upd = (
                await conn.execute(
                    update(tables.holds)
                    .where(tables.holds.c.id == cmd.hold_id, tables.holds.c.tenant_id == cmd.actor.tenant_id)
                    .values(
                        state=target.value,
                        explanation_received_at=at,
                        decision_due_at=new_dec_due,
                        next_deadline_at=nxt[0] if nxt else None,
                        next_deadline_kind=nxt[1].value if nxt else None,
                        version=cur.version + 1,
                    )
                    .returning(tables.holds)
                )
            ).one()
            await _record_event_and_audit(
                ctx=_AuditCtx(conn=conn, actor=cmd.actor, at=at),
                ev=_HoldEventCmd(
                    hold_id=cmd.hold_id,
                    from_state=cur.state,
                    to_state=target.value,
                    event="hold.explanation_received",
                    details={"explanation_id": str(exp_id), "late": is_late, "channel": cmd.channel.value},
                ),
            )
            return _row_to_hold(upd), is_late

    async def decide_hold(self, cmd: DecideHoldCmd) -> tuple[HoldRecord, list[NoticeRecord]]:
        at = ensure_utc(cmd.at)
        decider_uuid = _require_user_uuid(cmd.actor)
        async with tenant_tx(self._engine, cmd.actor.tenant_id) as conn:
            cur = await _load_hold_or_404(conn, tenant_id=cmd.actor.tenant_id, hold_id=cmd.hold_id)
            if cur.version != cmd.expected_version:
                msg = "Hold version conflict"
                raise ConflictError(msg)
            view = await _load_view(conn, cur)
            target = validate_decision(view, decision=cmd.decision)

            has_digital = await _account_has_digital_contact(conn, account_id=cur.account_id)
            dec_notify_due = _notice_due_from_cfg(at, has_digital, self._cfg)
            auto_rel: datetime | None = None
            ref_date: datetime | None = None
            ncrp_at: datetime | None = None
            released_at: datetime | None = None
            release_reason: str | None = None
            template_id = "HOLD_DECISION_REMOVED"

            if cmd.decision is HoldDecision.REMOVE:
                released_at = at
                release_reason = cmd.reason
                template_id = "HOLD_DECISION_REMOVED"
            elif cmd.decision is HoldDecision.CONTINUE_AND_REPORT:
                ncrp_at = at
                ref_date = self._cfg.auto_release_reference(decision_at=at, ncrp_reported_at=ncrp_at)
                max_exp = cur.max_expiry_at or deadline(
                    cur.placed_at or at, self._cfg.max_hold_days, self._cfg.day_counting
                )
                auto_rel = compute_auto_release_at(
                    reference_date=ref_date, max_expiry_at=max_exp, cfg=self._cfg
                )
                template_id = "HOLD_DECISION_CONTINUED"
                await conn.execute(
                    insert(tables.ncrp_reports).values(
                        id=new_id(),
                        tenant_id=cmd.actor.tenant_id,
                        hold_id=cmd.hold_id,
                        payload={
                            "hold_id": str(cmd.hold_id),
                            "account_id": str(cur.account_id),
                            "scope": cur.scope,
                            "amount_paise": cur.amount_paise,
                            "reason_codes": list(cur.reason_codes),
                            "ack_ref": cmd.ncrp_ack_ref or f"NCRP-SIM-{str(cmd.hold_id)[:8]}",
                        },
                        status="DRAFT",
                        created_at=at,
                    )
                )
                if self._cfg.str_required_when_mule_established:
                    await conn.execute(
                        insert(tables.jobs).values(
                            id=new_id(),
                            tenant_id=cmd.actor.tenant_id,
                            kind="str.check_due",
                            payload={"hold_id": str(cmd.hold_id), "case_id": str(cur.case_id or "")},
                            status="QUEUED",
                            priority=3,
                            run_at=at + timedelta(days=self._cfg.str_check_after_days),
                            attempts=0,
                            max_attempts=5,
                            dedupe_key=f"str_check_hold:{cmd.hold_id}",
                            created_at=at,
                        )
                    )
            else:
                template_id = "HOLD_LEA_DIRECTED"

            nxt_view = HoldView(
                **{
                    **_view_dict(view),
                    "state": target,
                    "decided_at": at,
                    "decision": cmd.decision,
                    "decision_notify_due_at": dec_notify_due,
                    "reference_date": ref_date,
                    "auto_release_at": auto_rel,
                }
            )
            nxt = compute_next_deadline(nxt_view)
            upd = (
                await conn.execute(
                    update(tables.holds)
                    .where(
                        tables.holds.c.id == cmd.hold_id,
                        tables.holds.c.tenant_id == cmd.actor.tenant_id,
                        tables.holds.c.version == cmd.expected_version,
                    )
                    .values(
                        state=target.value,
                        decided_at=at,
                        decision=cmd.decision.value,
                        decided_by=decider_uuid,
                        decision_reason=cmd.reason,
                        decision_notify_due_at=dec_notify_due,
                        reference_date=ref_date,
                        ncrp_reported_at=ncrp_at,
                        ncrp_ack_ref=cmd.ncrp_ack_ref,
                        auto_release_at=auto_rel,
                        released_at=released_at,
                        release_reason=release_reason,
                        next_deadline_at=nxt[0] if nxt else None,
                        next_deadline_kind=nxt[1].value if nxt else None,
                        version=cur.version + 1,
                    )
                    .returning(tables.holds)
                )
            ).first()
            if upd is None:
                msg = "Hold concurrent modification conflict"
                raise ConflictError(msg)

            notice = await _create_and_queue_notice(
                deps=_HoldNoticeDeps(conn=conn, keyring=self._keyring, renderer=self._renderer),
                cmd=_QueueNoticeCmd(
                    hold_row=upd,
                    template_id=template_id,
                    due_at=dec_notify_due,
                    is_decision=True,
                    at=at,
                ),
            )
            if cmd.decision is HoldDecision.REMOVE and cmd.released_genuine:
                await conn.execute(
                    insert(tables.outbox).values(
                        id=new_id(),
                        tenant_id=cmd.actor.tenant_id,
                        topic="consortium.signal",
                        payload={
                            "hold_id": str(cmd.hold_id),
                            "account_id": str(cur.account_id),
                            "signal": "RELEASED_GENUINE",
                        },
                        occurred_at=at,
                        attempts=0,
                    )
                )
                await conn.execute(
                    insert(tables.outbox).values(
                        id=new_id(),
                        tenant_id=cmd.actor.tenant_id,
                        topic="hold.released",
                        payload={"hold_id": str(cmd.hold_id), "reason": cmd.reason},
                        occurred_at=at,
                        attempts=0,
                    )
                )
            await _record_event_and_audit(
                ctx=_AuditCtx(conn=conn, actor=cmd.actor, at=at),
                ev=_HoldEventCmd(
                    hold_id=cmd.hold_id,
                    from_state=cur.state,
                    to_state=target.value,
                    event=f"hold.decided.{cmd.decision.value}",
                    details={"reason": cmd.reason},
                ),
            )
            return _row_to_hold(upd), [notice]

    async def apply_lea_instruction(
        self, cmd: ApplyLeaInstructionCmd
    ) -> tuple[HoldRecord, list[NoticeRecord]]:
        at = ensure_utc(cmd.at)
        async with tenant_tx(self._engine, cmd.actor.tenant_id) as conn:
            cur = await _load_hold_or_404(conn, tenant_id=cmd.actor.tenant_id, hold_id=cmd.hold_id)
            view = await _load_view(conn, cur)
            target = validate_lea_instruction(view, instruction=cmd.instruction)
            lea_id = new_id()
            valid_until = ensure_utc(cmd.valid_until) if cmd.valid_until is not None else None
            await conn.execute(
                insert(tables.lea_instructions).values(
                    id=lea_id,
                    tenant_id=cmd.actor.tenant_id,
                    hold_id=cmd.hold_id,
                    account_id=cur.account_id,
                    authority=cmd.authority,
                    reference_no=cmd.reference_no,
                    instruction=cmd.instruction.value,
                    valid_until=valid_until,
                    received_at=at,
                    document_ref=cmd.document_ref,
                )
            )
            nxt_view = HoldView(
                **{
                    **_view_dict(view),
                    "state": target,
                    "lea_valid_until": valid_until,
                }
            )
            nxt = compute_next_deadline(nxt_view)
            released_at = at if target is HoldState.RELEASED else None
            release_reason = f"LEA {cmd.instruction.value}: {cmd.reference_no}" if released_at else None
            upd = (
                await conn.execute(
                    update(tables.holds)
                    .where(tables.holds.c.id == cmd.hold_id, tables.holds.c.tenant_id == cmd.actor.tenant_id)
                    .values(
                        state=target.value,
                        lea_instruction_id=lea_id,
                        released_at=released_at,
                        release_reason=release_reason,
                        next_deadline_at=nxt[0] if nxt else None,
                        next_deadline_kind=nxt[1].value if nxt else None,
                        version=cur.version + 1,
                    )
                    .returning(tables.holds)
                )
            ).one()
            tpl = "HOLD_DECISION_REMOVED" if target is HoldState.RELEASED else "HOLD_LEA_DIRECTED"
            has_digital = await _account_has_digital_contact(conn, account_id=cur.account_id)
            notice = await _create_and_queue_notice(
                deps=_HoldNoticeDeps(conn=conn, keyring=self._keyring, renderer=self._renderer),
                cmd=_QueueNoticeCmd(
                    hold_row=upd,
                    template_id=tpl,
                    due_at=_notice_due_from_cfg(at, has_digital, self._cfg),
                    is_decision=True,
                    at=at,
                    authority=cmd.authority,
                    reference_no=cmd.reference_no,
                ),
            )
            await _record_event_and_audit(
                ctx=_AuditCtx(conn=conn, actor=cmd.actor, at=at),
                ev=_HoldEventCmd(
                    hold_id=cmd.hold_id,
                    from_state=cur.state,
                    to_state=target.value,
                    event=f"hold.lea.{cmd.instruction.value}",
                    details={"authority": cmd.authority, "reference_no": cmd.reference_no},
                ),
            )
            return _row_to_hold(upd), [notice]

    async def get_hold(self, *, tenant_id: UUID, hold_id: UUID) -> HoldRecord | None:
        async with tenant_tx(self._engine, tenant_id) as conn:
            row = (
                await conn.execute(
                    select(tables.holds).where(
                        tables.holds.c.tenant_id == tenant_id,
                        tables.holds.c.id == hold_id,
                    )
                )
            ).first()
            return _row_to_hold(row) if row is not None else None

    async def list_holds(
        self,
        *,
        tenant_id: UUID,
        state: HoldState | None,
        limit: int,
        cursor: str | None,
    ) -> Page[HoldRecord]:
        async with tenant_tx(self._engine, tenant_id) as conn:
            conds: list[Any] = [tables.holds.c.tenant_id == tenant_id]
            if state is not None:
                conds.append(tables.holds.c.state == state.value)
            if cursor is not None:
                cur_t, cur_id = decode_cursor(cursor, self._cursor_key)
                conds.append(tuple_(tables.holds.c.created_at, tables.holds.c.id) < (cur_t, cur_id))
            stmt = (
                select(tables.holds)
                .where(and_(*conds))
                .order_by(tables.holds.c.created_at.desc(), tables.holds.c.id.desc())
                .limit(limit + 1)
            )
            rows = (await conn.execute(stmt)).all()
            items = [_row_to_hold(r) for r in rows[:limit]]
            has_more = len(rows) > limit
            nxt = (
                encode_cursor(items[-1].created_at, items[-1].id, self._cursor_key)
                if has_more and items
                else None
            )
            return Page(items=items, next_cursor=nxt, has_more=has_more)

    async def get_hold_timeline(self, *, tenant_id: UUID, hold_id: UUID) -> list[HoldEventRecord]:
        async with tenant_tx(self._engine, tenant_id) as conn:
            await _load_hold_or_404(conn, tenant_id=tenant_id, hold_id=hold_id, for_update=False)
            rows = (
                await conn.execute(
                    select(tables.hold_events)
                    .where(
                        tables.hold_events.c.tenant_id == tenant_id,
                        tables.hold_events.c.hold_id == hold_id,
                    )
                    .order_by(tables.hold_events.c.effective_at.asc(), tables.hold_events.c.recorded_at.asc())
                )
            ).all()
            return [_row_to_event(r) for r in rows]

    async def list_customer_notices(self, *, tenant_id: UUID, customer_ref: str) -> list[NoticeRecord]:
        async with tenant_tx(self._engine, tenant_id) as conn:
            cust = (
                await conn.execute(
                    select(tables.customers.c.id).where(
                        tables.customers.c.tenant_id == tenant_id,
                        tables.customers.c.external_ref == customer_ref,
                    )
                )
            ).first()
            if cust is None:
                msg = "Customer not found"
                raise NotFoundError(msg)
            rows = (
                await conn.execute(
                    select(tables.notices)
                    .where(
                        tables.notices.c.tenant_id == tenant_id,
                        tables.notices.c.customer_id == cust.id,
                    )
                    .order_by(tables.notices.c.created_at.desc(), tables.notices.c.id.desc())
                )
            ).all()
            return [_row_to_notice(r, self._keyring) for r in rows]

    async def mark_notice_delivered(self, *, tenant_id: UUID, notice_id: UUID, at: datetime) -> None:
        delivered_at = ensure_utc(at)
        async with tenant_tx(self._engine, tenant_id) as conn:
            row = (
                await conn.execute(
                    update(tables.notices)
                    .where(
                        tables.notices.c.tenant_id == tenant_id,
                        tables.notices.c.id == notice_id,
                        # A retried delivery job must not move sent_at later and turn an
                        # on-time notice into a late one.
                        tables.notices.c.sent_at.is_(None),
                    )
                    .values(sent_at=delivered_at, delivery_status=NoticeDeliveryStatus.SIMULATED.value)
                    .returning(tables.notices)
                )
            ).first()
            if row is not None and row.hold_id is not None:
                cur = (
                    await conn.execute(
                        select(tables.holds)
                        .where(
                            tables.holds.c.tenant_id == tenant_id,
                            tables.holds.c.id == row.hold_id,
                        )
                        .with_for_update()
                    )
                ).first()
                if cur is not None:
                    is_dec = row.template_id.startswith(("HOLD_DECISION", "HOLD_AUTO", "HOLD_LEA"))
                    values: dict[str, Any] = (
                        {"decision_notified_at": delivered_at} if is_dec else {"notified_at": delivered_at}
                    )
                    view = await _load_view(conn, cur)
                    upd_view = HoldView(
                        **{
                            **_view_dict(view),
                            "notified_at": delivered_at if not is_dec else view.notified_at,
                            "decision_notified_at": delivered_at if is_dec else view.decision_notified_at,
                        }
                    )
                    nxt = compute_next_deadline(upd_view)
                    values["next_deadline_at"] = nxt[0] if nxt else None
                    values["next_deadline_kind"] = nxt[1].value if nxt else None
                    await conn.execute(
                        update(tables.holds)
                        .where(tables.holds.c.tenant_id == tenant_id, tables.holds.c.id == cur.id)
                        .values(**values)
                    )

    async def sweep_due_holds(self, *, now: datetime, limit: int = 100) -> int:
        now_utc = ensure_utc(now)
        async with platform_tx(self._engine) as conn:
            t_rows = (
                await conn.execute(
                    select(tables.tenants.c.id).where(tables.tenants.c.kind == TenantKind.BANK.value)
                )
            ).all()

        # Fair share: every tenant gets up to ceil(limit / tenants) holds per tick, so an
        # early tenant's backlog cannot consume the whole budget and starve the others.
        share = max(1, -(-limit // max(1, len(t_rows))))
        processed = 0
        for t_row in t_rows:
            if processed >= limit:
                break
            try:
                processed += await self._sweep_tenant_holds(
                    t_row.id, now=now_utc, limit=min(share, limit - processed)
                )
            except Exception:
                # One tenant's failure must not abort the sweep for every other tenant.
                _LOG.exception("hold_sweep_tenant_failed", tenant_id=str(t_row.id))
        return processed

    async def _sweep_tenant_holds(self, tenant_id: UUID, *, now: datetime, limit: int) -> int:
        processed = 0
        async with tenant_tx(self._engine, tenant_id) as conn:
            due_rows = (
                await conn.execute(
                    select(tables.holds)
                    .where(
                        tables.holds.c.tenant_id == tenant_id,
                        tables.holds.c.next_deadline_at.is_not(None),
                        tables.holds.c.next_deadline_at <= now,
                    )
                    .order_by(tables.holds.c.next_deadline_at.asc())
                    .limit(limit)
                    .with_for_update(skip_locked=True)
                )
            ).all()
            deps = _HoldNoticeDeps(conn=conn, keyring=self._keyring, renderer=self._renderer)
            for row in due_rows:
                try:
                    # Savepoint per hold: one bad hold (e.g. undecryptable data) is rolled
                    # back alone and logged instead of aborting the tenant's whole sweep.
                    async with conn.begin_nested():
                        await _sweep_one_hold(deps=deps, row=row, cfg=self._cfg, now=now)
                    processed += 1
                except Exception:
                    _LOG.exception("hold_sweep_row_failed", tenant_id=str(tenant_id), hold_id=str(row.id))
        return processed

    async def check_str_compliance(
        self,
        *,
        tenant_id: UUID,
        hold_id: UUID | None = None,
        case_id: UUID | None = None,
        at: datetime,
    ) -> bool:
        at_utc = ensure_utc(at)
        async with tenant_tx(self._engine, tenant_id) as conn:
            target_case_id = case_id
            if target_case_id is None and hold_id is not None:
                cur = (
                    await conn.execute(
                        select(tables.holds).where(
                            tables.holds.c.tenant_id == tenant_id,
                            tables.holds.c.id == hold_id,
                        )
                    )
                ).first()
                target_case_id = cur.case_id if cur is not None else None
            if target_case_id is None and hold_id is None:
                return False
            if target_case_id is not None:
                str_ready = (
                    await conn.execute(
                        select(tables.str_reports.c.id).where(
                            tables.str_reports.c.tenant_id == tenant_id,
                            tables.str_reports.c.case_id == target_case_id,
                            tables.str_reports.c.status.in_(
                                [StrReportStatus.READY.value, StrReportStatus.FILED_SIMULATED.value]
                            ),
                        )
                    )
                ).first()
                if str_ready is not None:
                    return True
            await _record_breach(
                conn=conn,
                cmd=_BreachCmd(
                    tenant_id=tenant_id,
                    hold_id=hold_id,
                    kind=SopBreachKind.STR_MISSING_FOR_CONFIRMED_MULE,
                    due_at=at_utc,
                    detected_at=at_utc,
                    details={"case_id": str(target_case_id) if target_case_id else None},
                ),
            )
            return False

    async def get_sop_mis(self, *, tenant_id: UUID, as_of: datetime) -> SopMisReport:
        async with tenant_tx(self._engine, tenant_id) as conn:
            rows = (
                await conn.execute(
                    select(
                        tables.holds.c.state,
                        tables.holds.c.scope,
                        func.count().label("cnt"),
                        func.coalesce(func.sum(tables.holds.c.amount_paise), 0).label("sum_paise"),
                    )
                    .where(tables.holds.c.tenant_id == tenant_id)
                    .group_by(tables.holds.c.state, tables.holds.c.scope)
                )
            ).all()
            open_breaches = int(
                (
                    await conn.execute(
                        select(func.count())
                        .select_from(tables.sop_breaches)
                        .where(
                            tables.sop_breaches.c.tenant_id == tenant_id,
                            tables.sop_breaches.c.resolved_at.is_(None),
                        )
                    )
                ).scalar_one()
            )
        counts: dict[str, int] = {}
        active_amt_cnt = 0
        active_amt_paise = 0
        active_acct_cnt = 0
        active_states = {s.value for s in ACTIVE_HOLD_STATES}
        for r in rows:
            counts[r.state] = counts.get(r.state, 0) + int(r.cnt)
            if r.state in active_states:
                if r.scope == HoldScope.AMOUNT.value:
                    active_amt_cnt += int(r.cnt)
                    active_amt_paise += int(r.sum_paise or 0)
                else:
                    active_acct_cnt += int(r.cnt)
        HOLDS_ACTIVE.labels(scope=HoldScope.AMOUNT.value).set(active_amt_cnt)
        HOLDS_ACTIVE.labels(scope=HoldScope.ACCOUNT.value).set(active_acct_cnt)
        return SopMisReport(
            tenant_id=tenant_id,
            as_of=ensure_utc(as_of),
            proposed_count=counts.get(HoldState.PROPOSED.value, 0),
            pending_second_approval_count=counts.get(HoldState.PENDING_SECOND_APPROVAL.value, 0),
            active_amount_holds_count=active_amt_cnt,
            active_amount_held_paise=active_amt_paise,
            active_account_holds_count=active_acct_cnt,
            under_review_count=counts.get(HoldState.UNDER_REVIEW.value, 0),
            continued_reported_count=counts.get(HoldState.CONTINUED_REPORTED.value, 0),
            lea_directed_count=counts.get(HoldState.LEA_DIRECTED.value, 0),
            released_count=counts.get(HoldState.RELEASED.value, 0),
            auto_released_count=counts.get(HoldState.AUTO_RELEASED.value, 0),
            open_breaches_count=open_breaches,
        )

    async def list_sop_breaches(
        self, *, tenant_id: UUID, limit: int, cursor: str | None
    ) -> Page[SopBreachRecord]:
        async with tenant_tx(self._engine, tenant_id) as conn:
            conds: list[Any] = [tables.sop_breaches.c.tenant_id == tenant_id]
            if cursor is not None:
                cur_t, cur_id = decode_cursor(cursor, self._cursor_key)
                conds.append(
                    tuple_(tables.sop_breaches.c.detected_at, tables.sop_breaches.c.id) < (cur_t, cur_id)
                )
            rows = (
                await conn.execute(
                    select(tables.sop_breaches)
                    .where(and_(*conds))
                    .order_by(tables.sop_breaches.c.detected_at.desc(), tables.sop_breaches.c.id.desc())
                    .limit(limit + 1)
                )
            ).all()
            items = [_row_to_breach(r) for r in rows[:limit]]
            has_more = len(rows) > limit
            nxt = (
                encode_cursor(items[-1].detected_at, items[-1].id, self._cursor_key)
                if has_more and items
                else None
            )
            return Page(items=items, next_cursor=nxt, has_more=has_more)


def _require_user_uuid(actor: HoldActor) -> UUID:
    if actor.user_id is None:
        msg = "Human user identity is required for SOP hold approval or decision"
        raise SopViolationError(msg)
    return actor.user_id


async def _load_hold_or_404(
    conn: AsyncConnection, *, tenant_id: UUID, hold_id: UUID, for_update: bool = True
) -> Any:
    # State-changing paths lock the row: every write below is computed from this read, so
    # without the lock a concurrent decision or sweep could be overwritten with stale state.
    stmt = select(tables.holds).where(
        tables.holds.c.tenant_id == tenant_id,
        tables.holds.c.id == hold_id,
    )
    if for_update:
        stmt = stmt.with_for_update()
    row = (await conn.execute(stmt)).first()
    if row is None:
        msg = "Hold not found"
        raise NotFoundError(msg)
    return row


async def _account_has_digital_contact(conn: AsyncConnection, *, account_id: UUID) -> bool:
    row = (
        await conn.execute(
            select(tables.customers.c.mobile_enc, tables.customers.c.email_enc)
            .select_from(
                tables.accounts.join(tables.customers, tables.accounts.c.customer_id == tables.customers.c.id)
            )
            .where(tables.accounts.c.id == account_id)
        )
    ).first()
    return row is not None and (row.mobile_enc is not None or row.email_enc is not None)


def _notice_due_from_cfg(at: datetime, has_digital: bool, cfg: SopConfig) -> datetime:
    return notice_due(at, has_digital, digital_sla_minutes=cfg.notify.digital_sla_minutes)


async def _activate_hold(
    *,
    deps: _HoldNoticeDeps,
    cmd: _ActivateHoldCmd,
) -> tuple[HoldRecord, list[NoticeRecord]]:
    conn = deps.conn
    cfg, cur, actor, at = cmd.cfg, cmd.cur, cmd.actor, cmd.at
    first_approver, second_approver = cmd.first_approver, cmd.second_approver
    acct_row = (
        await conn.execute(
            select(tables.accounts.c.closed_at, tables.customers.c.mobile_enc, tables.customers.c.email_enc)
            .select_from(
                tables.accounts.join(tables.customers, tables.accounts.c.customer_id == tables.customers.c.id)
            )
            .where(tables.accounts.c.id == cur.account_id)
        )
    ).first()
    has_digital = acct_row is not None and (acct_row.mobile_enc is not None or acct_row.email_enc is not None)
    closed_at = acct_row.closed_at if acct_row is not None else None
    snap = compute_activation_deadlines(
        placed_at=at,
        has_digital_contact=has_digital,
        account_closed_at=closed_at,
        cfg=cfg,
    )
    values: dict[str, Any] = {
        "state": HoldState.ACTIVE_AWAITING_EXPLANATION.value,
        "placed_at": snap.placed_at,
        "notify_due_at": snap.notify_due_at,
        "explanation_due_at": snap.explanation_due_at,
        "decision_due_at": snap.decision_due_at,
        "max_expiry_at": snap.max_expiry_at,
        "retention_until": snap.retention_until,
        "next_deadline_at": snap.next_deadline_at,
        "next_deadline_kind": snap.next_deadline_kind.value,
        "version": cur.version + 1,
    }
    if second_approver is None:
        values["approved_by"] = first_approver
        values["approved_at"] = at
    else:
        values["second_approved_by"] = second_approver
        values["second_approved_at"] = at
    upd = (
        await conn.execute(
            update(tables.holds)
            .where(
                tables.holds.c.id == cur.id,
                tables.holds.c.tenant_id == actor.tenant_id,
                tables.holds.c.version == cur.version,
            )
            .values(**values)
            .returning(tables.holds)
        )
    ).first()
    if upd is None:
        msg = "Hold concurrent modification conflict"
        raise ConflictError(msg)

    tpl = "HOLD_PLACED_AMOUNT" if cur.scope == HoldScope.AMOUNT.value else "HOLD_PLACED_ACCOUNT"
    notice = await _create_and_queue_notice(
        deps=deps,
        cmd=_QueueNoticeCmd(
            hold_row=upd,
            template_id=tpl,
            due_at=snap.notify_due_at,
            is_decision=False,
            at=at,
        ),
    )
    await conn.execute(
        insert(tables.outbox).values(
            id=new_id(),
            tenant_id=actor.tenant_id,
            topic="hold.placed",
            payload={"hold_id": str(cur.id), "scope": cur.scope, "amount_paise": cur.amount_paise},
            occurred_at=at,
            attempts=0,
        )
    )
    await _record_event_and_audit(
        ctx=_AuditCtx(conn=conn, actor=actor, at=at),
        ev=_HoldEventCmd(
            hold_id=cur.id,
            from_state=cur.state,
            to_state=HoldState.ACTIVE_AWAITING_EXPLANATION.value,
            event="hold.activated",
            details={"notify_due_at": snap.notify_due_at.isoformat()},
        ),
    )
    return _row_to_hold(upd), [notice]


async def _create_and_queue_notice(*, deps: _HoldNoticeDeps, cmd: _QueueNoticeCmd) -> NoticeRecord:
    h = cmd.hold_row
    joined = (
        await deps.conn.execute(
            select(
                tables.accounts.c.account_number_enc,
                tables.customers.c.id.label("customer_id"),
                tables.customers.c.preferred_language,
                tables.tenants.c.nodal_officer,
            )
            .select_from(
                tables.accounts.join(
                    tables.customers, tables.accounts.c.customer_id == tables.customers.c.id
                ).join(tables.tenants, tables.accounts.c.tenant_id == tables.tenants.c.id)
            )
            .where(tables.accounts.c.id == h.account_id)
        )
    ).one()
    aad = str(h.tenant_id).encode("utf-8")
    # Tenant-bound AAD only: a no-AAD fallback would accept a blob copied from another tenant.
    acct_num = deps.keyring.decrypt(joined.account_number_enc, aad=aad).decode("utf-8")
    rendered = render_hold_notice(
        deps.renderer,
        params=HoldNoticeRenderInput(
            template_id=cmd.template_id,
            language=str(joined.preferred_language),
            hold_ref=str(h.id),
            account_number=acct_num,
            amount_paise=h.amount_paise,
            reasons=tuple(h.reason_codes),
            nodal_officer=dict(joined.nodal_officer or {}),
            explanation_due_at=h.explanation_due_at,
            decided_at=h.decided_at,
            auto_release_at=h.auto_release_at,
            max_expiry_at=h.max_expiry_at,
            released_at=h.released_at,
            ncrp_ack_ref=h.ncrp_ack_ref,
            authority=cmd.authority,
            reference_no=cmd.reference_no,
        ),
        channel=NoticeChannel.IN_APP.value,
    )
    notice_id = new_id()
    await deps.conn.execute(
        insert(tables.notices).values(
            id=notice_id,
            tenant_id=h.tenant_id,
            customer_id=joined.customer_id,
            hold_id=h.id,
            decision_id=None,
            template_id=rendered.template_id,
            template_version=rendered.template_version,
            template_sha256=rendered.template_sha256,
            language=rendered.language,
            channel=NoticeChannel.IN_APP.value,
            rendered_body_enc=deps.keyring.encrypt(rendered.body, aad=aad),
            due_at=cmd.due_at,
            sent_at=None,
            delivery_status=NoticeDeliveryStatus.QUEUED.value,
            created_at=cmd.at,
        )
    )
    await deps.conn.execute(
        insert(tables.outbox).values(
            id=new_id(),
            tenant_id=h.tenant_id,
            topic="hold.notice_due",
            payload={"notice_id": str(notice_id), "hold_id": str(h.id)},
            occurred_at=cmd.at,
            attempts=0,
        )
    )
    return NoticeRecord(
        id=notice_id,
        tenant_id=h.tenant_id,
        customer_id=joined.customer_id,
        hold_id=h.id,
        decision_id=None,
        template_id=rendered.template_id,
        template_version=rendered.template_version,
        template_sha256=rendered.template_sha256,
        language=rendered.language,
        channel=NoticeChannel.IN_APP,
        body=rendered.body,
        due_at=cmd.due_at,
        sent_at=None,
        delivery_status=NoticeDeliveryStatus.QUEUED,
        created_at=cmd.at,
    )


async def _sweep_one_hold(*, deps: _HoldNoticeDeps, row: Any, cfg: SopConfig, now: datetime) -> None:
    conn = deps.conn
    view = await _load_view(conn, row)
    cur_state = view.state
    system_actor = HoldActor(
        tenant_id=row.tenant_id,
        actor_type=ActorType.SYSTEM,
        actor_id="sweeper",
        user_id=None,
    )

    if (
        view.notified_at is None
        and view.notify_due_at is not None
        and view.notify_due_at <= now
        and not view.notice_breach_recorded
    ):
        await _record_breach(
            conn=conn,
            cmd=_BreachCmd(
                tenant_id=row.tenant_id,
                hold_id=row.id,
                kind=SopBreachKind.NOTICE_LATE,
                due_at=view.notify_due_at,
                detected_at=now,
                details={"kind": "HOLD_NOTICE"},
            ),
        )
        SWEEPER_LAG_SECONDS.labels(sweeper="holds").observe(
            max(0.0, (now - view.notify_due_at).total_seconds())
        )
        view = replace(view, notice_breach_recorded=True)

    if (
        view.decision_notified_at is None
        and view.decision_notify_due_at is not None
        and view.decision_notify_due_at <= now
        and not view.decision_notice_breach_recorded
    ):
        await _record_breach(
            conn=conn,
            cmd=_BreachCmd(
                tenant_id=row.tenant_id,
                hold_id=row.id,
                kind=SopBreachKind.DECISION_NOTICE_LATE,
                due_at=view.decision_notify_due_at,
                detected_at=now,
                details={"kind": "HOLD_DECISION_NOTICE"},
            ),
        )
        view = replace(view, decision_notice_breach_recorded=True)

    if (
        cur_state is HoldState.ACTIVE_AWAITING_EXPLANATION
        and view.explanation_due_at
        and view.explanation_due_at <= now
    ):
        eff = view.explanation_due_at
        SWEEPER_LAG_SECONDS.labels(sweeper="holds").observe(max(0.0, (now - eff).total_seconds()))
        cur_state = HoldState.UNDER_REVIEW
        view = HoldView(**{**_view_dict(view), "state": cur_state})
        await conn.execute(
            update(tables.holds)
            .where(tables.holds.c.id == row.id)
            .values(state=cur_state.value, version=row.version + 1)
        )
        await _record_event_and_audit(
            ctx=_AuditCtx(conn=conn, actor=system_actor, at=eff),
            ev=_HoldEventCmd(
                hold_id=row.id,
                from_state=row.state,
                to_state=cur_state.value,
                event="hold.explanation_window_elapsed",
                details={"effective_at": eff.isoformat()},
            ),
        )

    if (
        cur_state is HoldState.UNDER_REVIEW
        and view.decision_due_at is not None
        and view.decision_due_at <= now
        and not view.decision_breach_recorded
        and (view.max_expiry_at is None or view.max_expiry_at > now)
    ):
        eff = view.decision_due_at
        SWEEPER_LAG_SECONDS.labels(sweeper="holds").observe(max(0.0, (now - eff).total_seconds()))
        await _record_breach(
            conn=conn,
            cmd=_BreachCmd(
                tenant_id=row.tenant_id,
                hold_id=row.id,
                kind=SopBreachKind.DECISION_LATE,
                due_at=eff,
                detected_at=now,
                details={"policy": cfg.missed_decision_policy},
            ),
        )
        view = HoldView(**{**_view_dict(view), "decision_breach_recorded": True})
        await _record_event_and_audit(
            ctx=_AuditCtx(conn=conn, actor=system_actor, at=eff),
            ev=_HoldEventCmd(
                hold_id=row.id,
                from_state=cur_state.value,
                to_state=cur_state.value,
                event="hold.decision_deadline_breached",
                details={"due_at": eff.isoformat()},
            ),
        )

    terminal_eff: datetime | None = None
    terminal_event = ""
    if cur_state is HoldState.CONTINUED_REPORTED and view.auto_release_at and view.auto_release_at <= now:
        terminal_eff = view.auto_release_at
        terminal_event = "hold.auto_released_continuation"
        cur_state = HoldState.AUTO_RELEASED
    elif (
        cur_state
        in (
            HoldState.ACTIVE_AWAITING_EXPLANATION,
            HoldState.UNDER_REVIEW,
            HoldState.CONTINUED_REPORTED,
        )
        and view.max_expiry_at
        and view.max_expiry_at <= now
    ):
        terminal_eff = view.max_expiry_at
        terminal_event = "hold.max_expiry_auto_released"
        cur_state = HoldState.AUTO_RELEASED
        await _record_breach(
            conn=conn,
            cmd=_BreachCmd(
                tenant_id=row.tenant_id,
                hold_id=row.id,
                kind=SopBreachKind.HOLD_EXCEEDED_MAX,
                due_at=terminal_eff,
                detected_at=now,
                details={"max_hold_days": cfg.max_hold_days},
            ),
        )
    elif cur_state is HoldState.LEA_DIRECTED and view.lea_valid_until and view.lea_valid_until <= now:
        terminal_eff = view.lea_valid_until
        terminal_event = "hold.lea_valid_until_expired"
        cur_state = HoldState.RELEASED

    nxt = compute_next_deadline(HoldView(**{**_view_dict(view), "state": cur_state}))
    if terminal_eff is not None:
        SWEEPER_LAG_SECONDS.labels(sweeper="holds").observe(max(0.0, (now - terminal_eff).total_seconds()))
        upd = (
            await conn.execute(
                update(tables.holds)
                .where(tables.holds.c.id == row.id)
                .values(
                    state=cur_state.value,
                    released_at=terminal_eff,
                    release_reason=terminal_event,
                    next_deadline_at=None,
                    next_deadline_kind=None,
                    version=row.version + 1,
                )
                .returning(tables.holds)
            )
        ).one()
        has_digital = await _account_has_digital_contact(conn, account_id=row.account_id)
        await _create_and_queue_notice(
            deps=deps,
            cmd=_QueueNoticeCmd(
                hold_row=upd,
                template_id="HOLD_AUTO_RELEASED",
                due_at=_notice_due_from_cfg(now, has_digital, cfg),
                is_decision=True,
                at=now,
            ),
        )
        await _record_event_and_audit(
            ctx=_AuditCtx(conn=conn, actor=system_actor, at=terminal_eff),
            ev=_HoldEventCmd(
                hold_id=row.id,
                from_state=row.state,
                to_state=cur_state.value,
                event=terminal_event,
                details={"effective_at": terminal_eff.isoformat()},
            ),
        )
    else:
        await conn.execute(
            update(tables.holds)
            .where(tables.holds.c.id == row.id)
            .values(
                next_deadline_at=nxt[0] if nxt else None,
                next_deadline_kind=nxt[1].value if nxt else None,
            )
        )


async def _record_breach(*, conn: AsyncConnection, cmd: _BreachCmd) -> None:
    lag = int(max(0.0, (cmd.detected_at - cmd.due_at).total_seconds()))
    await conn.execute(
        insert(tables.sop_breaches).values(
            id=new_id(),
            tenant_id=cmd.tenant_id,
            hold_id=cmd.hold_id,
            kind=cmd.kind.value,
            due_at=cmd.due_at,
            detected_at=cmd.detected_at,
            lag_seconds=lag,
            details=cmd.details,
        )
    )
    SOP_BREACHES_TOTAL.labels(kind=cmd.kind.value).inc()


async def _record_event_and_audit(*, ctx: _AuditCtx, ev: _HoldEventCmd) -> None:
    await ctx.conn.execute(
        insert(tables.hold_events).values(
            id=new_id(),
            tenant_id=ctx.actor.tenant_id,
            hold_id=ev.hold_id,
            from_state=ev.from_state,
            to_state=ev.to_state,
            event=ev.event,
            actor_type=ctx.actor.actor_type.value,
            actor_id=ctx.actor.actor_id,
            effective_at=ctx.at,
            recorded_at=ctx.at,
            details=ev.details,
        )
    )
    await append_audit_entry(
        ctx.conn,
        AuditWriteInput(
            tenant_id=ctx.actor.tenant_id,
            occurred_at=ctx.at,
            actor_type=ctx.actor.actor_type,
            actor_id=ctx.actor.actor_id,
            action=ev.event,
            entity_type="HOLD",
            entity_id=str(ev.hold_id),
            request_id=ctx.actor.request_id,
            payload={"from": ev.from_state, "to": ev.to_state, **ev.details},
        ),
    )


def _row_to_hold(row: Any) -> HoldRecord:
    return HoldRecord(
        id=row.id,
        tenant_id=row.tenant_id,
        case_id=row.case_id,
        account_id=row.account_id,
        scope=HoldScope(row.scope),
        amount_paise=int(row.amount_paise) if row.amount_paise is not None else None,
        basis=HoldBasis(row.basis),
        linked_txn_refs=tuple(row.linked_txn_refs or ()),
        reason_codes=tuple(row.reason_codes or ()),
        justification=row.justification,
        state=HoldState(row.state),
        sop_version=row.sop_version,
        proposed_by=row.proposed_by,
        proposed_at=row.proposed_at,
        approved_by=row.approved_by,
        approved_at=row.approved_at,
        second_approved_by=row.second_approved_by,
        second_approved_at=row.second_approved_at,
        placed_at=row.placed_at,
        notify_due_at=row.notify_due_at,
        notified_at=row.notified_at,
        explanation_due_at=row.explanation_due_at,
        explanation_received_at=row.explanation_received_at,
        decision_due_at=row.decision_due_at,
        decided_at=row.decided_at,
        decision=HoldDecision(row.decision) if row.decision else None,
        decided_by=row.decided_by,
        decision_reason=row.decision_reason,
        decision_notify_due_at=row.decision_notify_due_at,
        decision_notified_at=row.decision_notified_at,
        reference_date=row.reference_date,
        ncrp_reported_at=row.ncrp_reported_at,
        ncrp_ack_ref=row.ncrp_ack_ref,
        auto_release_at=row.auto_release_at,
        max_expiry_at=row.max_expiry_at,
        released_at=row.released_at,
        release_reason=row.release_reason,
        lea_instruction_id=row.lea_instruction_id,
        next_deadline_at=row.next_deadline_at,
        next_deadline_kind=row.next_deadline_kind,
        retention_until=row.retention_until,
        version=int(row.version),
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _row_to_view(row: Any) -> HoldView:
    return HoldView(
        id=row.id,
        scope=HoldScope(row.scope),
        amount_paise=int(row.amount_paise) if row.amount_paise is not None else None,
        basis=HoldBasis(row.basis),
        state=HoldState(row.state),
        proposed_by=row.proposed_by,
        approved_by=row.approved_by,
        second_approved_by=row.second_approved_by,
        placed_at=row.placed_at,
        notify_due_at=row.notify_due_at,
        notified_at=row.notified_at,
        explanation_due_at=row.explanation_due_at,
        explanation_received_at=row.explanation_received_at,
        decision_due_at=row.decision_due_at,
        decided_at=row.decided_at,
        decision=HoldDecision(row.decision) if row.decision else None,
        decision_notify_due_at=row.decision_notify_due_at,
        decision_notified_at=row.decision_notified_at,
        reference_date=row.reference_date,
        auto_release_at=row.auto_release_at,
        max_expiry_at=row.max_expiry_at,
        lea_valid_until=None,
        decision_breach_recorded=False,
    )


async def _load_view(conn: AsyncConnection, row: Any) -> HoldView:
    """Build the domain view including state that lives outside the `holds` row.

    `lea_valid_until` is stored on the linked `lea_instructions` row, and the
    "breach already recorded" flags come from `sop_breaches`, so SOP deadlines are
    enforced and breached exactly once across sweeper ticks.
    """
    base = _row_to_view(row)
    lea_valid_until: datetime | None = None
    if getattr(row, "lea_instruction_id", None) is not None:
        lea_valid_until = (
            await conn.execute(
                select(tables.lea_instructions.c.valid_until).where(
                    tables.lea_instructions.c.tenant_id == row.tenant_id,
                    tables.lea_instructions.c.id == row.lea_instruction_id,
                )
            )
        ).scalar_one_or_none()
    breach_rows = (
        await conn.execute(
            select(tables.sop_breaches.c.kind)
            .where(
                tables.sop_breaches.c.tenant_id == row.tenant_id,
                tables.sop_breaches.c.hold_id == row.id,
            )
            .distinct()
        )
    ).all()
    kinds = {str(r.kind) for r in breach_rows}
    return replace(
        base,
        lea_valid_until=ensure_utc(lea_valid_until) if lea_valid_until is not None else None,
        decision_breach_recorded=SopBreachKind.DECISION_LATE.value in kinds,
        notice_breach_recorded=SopBreachKind.NOTICE_LATE.value in kinds,
        decision_notice_breach_recorded=SopBreachKind.DECISION_NOTICE_LATE.value in kinds,
    )


def _view_dict(v: HoldView) -> dict[str, Any]:
    return {
        "id": v.id,
        "scope": v.scope,
        "amount_paise": v.amount_paise,
        "basis": v.basis,
        "state": v.state,
        "proposed_by": v.proposed_by,
        "approved_by": v.approved_by,
        "second_approved_by": v.second_approved_by,
        "placed_at": v.placed_at,
        "notify_due_at": v.notify_due_at,
        "notified_at": v.notified_at,
        "explanation_due_at": v.explanation_due_at,
        "explanation_received_at": v.explanation_received_at,
        "decision_due_at": v.decision_due_at,
        "decided_at": v.decided_at,
        "decision": v.decision,
        "decision_notify_due_at": v.decision_notify_due_at,
        "decision_notified_at": v.decision_notified_at,
        "reference_date": v.reference_date,
        "auto_release_at": v.auto_release_at,
        "max_expiry_at": v.max_expiry_at,
        "lea_valid_until": v.lea_valid_until,
        "decision_breach_recorded": v.decision_breach_recorded,
        "notice_breach_recorded": v.notice_breach_recorded,
        "decision_notice_breach_recorded": v.decision_notice_breach_recorded,
    }


def _row_to_event(row: Any) -> HoldEventRecord:
    return HoldEventRecord(
        id=row.id,
        tenant_id=row.tenant_id,
        hold_id=row.hold_id,
        from_state=row.from_state,
        to_state=row.to_state,
        event=row.event,
        actor_type=ActorType(row.actor_type),
        actor_id=row.actor_id,
        effective_at=row.effective_at,
        recorded_at=row.recorded_at,
        details=dict(row.details or {}),
    )


def _row_to_notice(row: Any, keyring: AesGcmKeyring) -> NoticeRecord:
    aad = str(row.tenant_id).encode("utf-8")
    body = keyring.decrypt(row.rendered_body_enc, aad=aad).decode("utf-8")
    return NoticeRecord(
        id=row.id,
        tenant_id=row.tenant_id,
        customer_id=row.customer_id,
        hold_id=row.hold_id,
        decision_id=row.decision_id,
        template_id=row.template_id,
        template_version=row.template_version,
        template_sha256=row.template_sha256,
        language=row.language,
        channel=NoticeChannel(row.channel),
        body=body,
        due_at=row.due_at,
        sent_at=row.sent_at,
        delivery_status=NoticeDeliveryStatus(row.delivery_status),
        created_at=row.created_at,
    )


def _row_to_breach(row: Any) -> SopBreachRecord:
    return SopBreachRecord(
        id=row.id,
        tenant_id=row.tenant_id,
        hold_id=row.hold_id,
        kind=SopBreachKind(row.kind),
        due_at=row.due_at,
        detected_at=row.detected_at,
        lag_seconds=int(row.lag_seconds),
        details=dict(row.details or {}),
        resolved_at=row.resolved_at,
    )
