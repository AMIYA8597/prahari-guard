"""In-memory HoldsRepository implementation mirroring PostgresHoldsRepository for unit & API tests."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from prahari.adapters.config_files import default_sop_config
from prahari.adapters.notify.notices import HoldNoticeRenderInput, NoticeRenderer, render_hold_notice
from prahari.core.errors import ConflictError, NotFoundError, SopViolationError
from prahari.core.ids import new_id
from prahari.core.pagination import Page, decode_cursor, encode_cursor
from prahari.core.timeutil import deadline, ensure_utc, notice_due
from prahari.domain.enums import (
    AccountStatus,
    AccountType,
    ActorType,
    HoldDecision,
    HoldScope,
    HoldState,
    NoticeChannel,
    NoticeDeliveryStatus,
    SopBreachKind,
)
from prahari.domain.holds import (
    ACTIVE_HOLD_STATES,
    TERMINAL_HOLD_STATES,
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


@dataclass(frozen=True, slots=True)
class _FakeNoticeSpec:
    h: HoldRecord
    template_id: str
    due_at: datetime
    at: datetime
    authority: str = ""
    reference_no: str = ""


@dataclass(frozen=True, slots=True)
class _FakeEvent:
    hold_id: UUID
    from_state: str | None
    to_state: str
    event: str
    eff: datetime
    details: dict[str, Any] | None = None


@dataclass
class FakeAccountMeta:
    """Synthetic account + customer metadata held by InMemoryHoldsRepository."""

    tenant_id: UUID
    account_id: UUID
    customer_id: UUID
    customer_ref: str
    account_number: str
    account_type: AccountType
    status: AccountStatus
    balance_paise: int
    has_digital_contact: bool = True
    preferred_language: str = "en"
    closed_at: datetime | None = None
    nodal_officer: dict[str, Any] = field(
        default_factory=lambda: {
            "name": "A. Sen (Synthetic)",
            "email": "nodal@prba.example.test",
            "phone": "+91-1800-000-1930",
        }
    )


class InMemoryHoldsRepository:
    """Deterministic in-memory implementation of `HoldsRepository`."""

    def __init__(
        self,
        *,
        cursor_signing_key: bytes,
        sop_config: SopConfig | None = None,
        renderer: NoticeRenderer | None = None,
    ) -> None:
        self._cursor_key = cursor_signing_key
        self._cfg = sop_config or default_sop_config()
        self._renderer = renderer or NoticeRenderer()
        self.accounts: dict[tuple[UUID, UUID], FakeAccountMeta] = {}
        self.holds: dict[tuple[UUID, UUID], HoldRecord] = {}
        self.events: dict[tuple[UUID, UUID], list[HoldEventRecord]] = {}
        self.notices: dict[tuple[UUID, UUID], NoticeRecord] = {}
        self.breaches: dict[tuple[UUID, UUID], SopBreachRecord] = {}
        self.ready_str_case_ids: set[UUID] = set()
        self.outbox: list[dict[str, Any]] = []
        self.lea_valid_until: dict[UUID, datetime | None] = {}
        self.decision_breach_logged: set[UUID] = set()

    def register_account(self, acct: FakeAccountMeta) -> None:
        self.accounts[(acct.tenant_id, acct.account_id)] = acct

    async def propose_hold(self, cmd: ProposeHoldCmd) -> HoldRecord:
        at = ensure_utc(cmd.at)
        acct = self.accounts.get((cmd.actor.tenant_id, cmd.account_id))
        if acct is None:
            msg = "Account not found"
            raise NotFoundError(msg)
        existing_acct = any(
            h.account_id == cmd.account_id
            and h.scope is HoldScope.ACCOUNT
            and h.state not in TERMINAL_HOLD_STATES
            for h in self.holds.values()
            if h.tenant_id == cmd.actor.tenant_id
        )
        effective = compute_effective_amount_paise(
            HoldEligibilityInput(
                scope=cmd.scope,
                requested_amount_paise=cmd.amount_paise,
                account_balance_paise=acct.balance_paise,
                account_type=acct.account_type,
                account_status=acct.status,
                justification=cmd.justification,
                existing_active_account_hold=existing_acct,
            ),
            self._cfg,
        )
        hold_id = new_id()
        rec = HoldRecord(
            id=hold_id,
            tenant_id=cmd.actor.tenant_id,
            case_id=cmd.case_id,
            account_id=cmd.account_id,
            scope=cmd.scope,
            amount_paise=effective,
            basis=cmd.basis,
            linked_txn_refs=cmd.linked_txn_refs,
            reason_codes=cmd.reason_codes,
            justification=cmd.justification,
            state=HoldState.PROPOSED,
            sop_version=self._cfg.sop_version,
            proposed_by=cmd.actor.actor_id,
            proposed_at=at,
            approved_by=None,
            approved_at=None,
            second_approved_by=None,
            second_approved_at=None,
            placed_at=None,
            notify_due_at=None,
            notified_at=None,
            explanation_due_at=None,
            explanation_received_at=None,
            decision_due_at=None,
            decided_at=None,
            decision=None,
            decided_by=None,
            decision_reason=None,
            decision_notify_due_at=None,
            decision_notified_at=None,
            reference_date=None,
            ncrp_reported_at=None,
            ncrp_ack_ref=None,
            auto_release_at=None,
            max_expiry_at=None,
            released_at=None,
            release_reason=None,
            lea_instruction_id=None,
            next_deadline_at=None,
            next_deadline_kind=None,
            retention_until=None,
            version=1,
            created_at=at,
            updated_at=at,
        )
        self.holds[(cmd.actor.tenant_id, hold_id)] = rec
        self._append_event(
            cmd.actor, _FakeEvent(hold_id, None, HoldState.PROPOSED.value, "hold.proposed", at)
        )
        return rec

    async def approve_hold(self, cmd: ApproveHoldCmd) -> tuple[HoldRecord, list[NoticeRecord]]:
        at = ensure_utc(cmd.at)
        approver = _require_uid(cmd.actor)
        cur = self._get_or_404(cmd.actor.tenant_id, cmd.hold_id)
        if cur.version != cmd.expected_version:
            msg = "Hold version conflict"
            raise ConflictError(msg)
        target = validate_first_approval(_to_view(cur, self), approver_id=approver)
        if target is HoldState.PENDING_SECOND_APPROVAL:
            upd = replace(
                cur,
                state=target,
                approved_by=approver,
                approved_at=at,
                version=cur.version + 1,
                updated_at=at,
            )
            self.holds[(cur.tenant_id, cur.id)] = upd
            self._append_event(
                cmd.actor, _FakeEvent(cur.id, cur.state.value, target.value, "hold.first_approved", at)
            )
            return upd, []
        return self._activate(cur, cmd.actor, approver, None, at)

    async def second_approve_hold(self, cmd: ApproveHoldCmd) -> tuple[HoldRecord, list[NoticeRecord]]:
        at = ensure_utc(cmd.at)
        approver = _require_uid(cmd.actor)
        cur = self._get_or_404(cmd.actor.tenant_id, cmd.hold_id)
        if cur.version != cmd.expected_version:
            msg = "Hold version conflict"
            raise ConflictError(msg)
        validate_second_approval(
            _to_view(cur, self), second_approver_id=approver, roles=cmd.actor.roles, cfg=self._cfg
        )
        return self._activate(cur, cmd.actor, cur.approved_by, approver, at)

    async def reject_hold(self, cmd: RejectHoldCmd) -> HoldRecord:
        at = ensure_utc(cmd.at)
        cur = self._get_or_404(cmd.actor.tenant_id, cmd.hold_id)
        if cur.version != cmd.expected_version:
            msg = "Hold version conflict"
            raise ConflictError(msg)
        target = validate_rejection(_to_view(cur, self))
        upd = replace(
            cur,
            state=target,
            release_reason=cmd.reason,
            released_at=at,
            next_deadline_at=None,
            next_deadline_kind=None,
            version=cur.version + 1,
            updated_at=at,
        )
        self.holds[(cur.tenant_id, cur.id)] = upd
        self._append_event(cmd.actor, _FakeEvent(cur.id, cur.state.value, target.value, "hold.rejected", at))
        return upd

    async def record_explanation(self, cmd: RecordExplanationCmd) -> tuple[HoldRecord, bool]:
        at = ensure_utc(cmd.at)
        cur = self._get_or_404(cmd.actor.tenant_id, cmd.hold_id)
        target, is_late, dec_due = compute_explanation_intake(
            _to_view(cur, self), received_at=at, cfg=self._cfg
        )
        interim = replace(
            cur,
            state=target,
            explanation_received_at=at,
            decision_due_at=dec_due,
            version=cur.version + 1,
            updated_at=at,
        )
        nxt = compute_next_deadline(_to_view(interim, self))
        upd = replace(
            interim,
            next_deadline_at=nxt[0] if nxt else None,
            next_deadline_kind=nxt[1].value if nxt else None,
        )
        self.holds[(cur.tenant_id, cur.id)] = upd
        self._append_event(
            cmd.actor,
            _FakeEvent(
                cur.id,
                cur.state.value,
                target.value,
                "hold.explanation_received",
                at,
                {"late": is_late},
            ),
        )
        return upd, is_late

    async def decide_hold(self, cmd: DecideHoldCmd) -> tuple[HoldRecord, list[NoticeRecord]]:
        at = ensure_utc(cmd.at)
        decider = _require_uid(cmd.actor)
        cur = self._get_or_404(cmd.actor.tenant_id, cmd.hold_id)
        if cur.version != cmd.expected_version:
            msg = "Hold version conflict"
            raise ConflictError(msg)
        target = validate_decision(_to_view(cur, self), decision=cmd.decision)
        acct = self.accounts[(cur.tenant_id, cur.account_id)]
        dec_due = notice_due(
            at, acct.has_digital_contact, digital_sla_minutes=self._cfg.notify.digital_sla_minutes
        )
        tpl = "HOLD_DECISION_REMOVED"
        ref_date = cur.reference_date
        auto_rel = cur.auto_release_at
        ncrp_at = cur.ncrp_reported_at
        rel_at = cur.released_at
        rel_reason = cur.release_reason

        if cmd.decision is HoldDecision.REMOVE:
            rel_at = at
            rel_reason = cmd.reason
        elif cmd.decision is HoldDecision.CONTINUE_AND_REPORT:
            tpl = "HOLD_DECISION_CONTINUED"
            ncrp_at = at
            ref_date = self._cfg.auto_release_reference(decision_at=at, ncrp_reported_at=ncrp_at)
            max_exp = cur.max_expiry_at or deadline(
                cur.placed_at or at, self._cfg.max_hold_days, self._cfg.day_counting
            )
            auto_rel = compute_auto_release_at(reference_date=ref_date, max_expiry_at=max_exp, cfg=self._cfg)
            self.outbox.append(
                {
                    "topic": "str.check_due",
                    "hold_id": str(cur.id),
                    "run_at": at + timedelta(days=self._cfg.str_check_after_days),
                }
            )
        else:
            tpl = "HOLD_LEA_DIRECTED"

        interim = replace(
            cur,
            state=target,
            decided_at=at,
            decision=cmd.decision,
            decided_by=decider,
            decision_reason=cmd.reason,
            decision_notify_due_at=dec_due,
            reference_date=ref_date,
            ncrp_reported_at=ncrp_at,
            ncrp_ack_ref=cmd.ncrp_ack_ref,
            auto_release_at=auto_rel,
            released_at=rel_at,
            release_reason=rel_reason,
            version=cur.version + 1,
            updated_at=at,
        )
        nxt = compute_next_deadline(_to_view(interim, self))
        upd = replace(
            interim,
            next_deadline_at=nxt[0] if nxt else None,
            next_deadline_kind=nxt[1].value if nxt else None,
        )
        self.holds[(cur.tenant_id, cur.id)] = upd
        notice = self._queue_notice(_FakeNoticeSpec(upd, tpl, dec_due, at))
        if cmd.decision is HoldDecision.REMOVE and cmd.released_genuine:
            self.outbox.append(
                {"topic": "consortium.signal", "hold_id": str(cur.id), "signal": "RELEASED_GENUINE"}
            )
        self._append_event(
            cmd.actor,
            _FakeEvent(cur.id, cur.state.value, target.value, f"hold.decided.{cmd.decision.value}", at),
        )
        return upd, [notice]

    async def apply_lea_instruction(
        self, cmd: ApplyLeaInstructionCmd
    ) -> tuple[HoldRecord, list[NoticeRecord]]:
        at = ensure_utc(cmd.at)
        cur = self._get_or_404(cmd.actor.tenant_id, cmd.hold_id)
        target = validate_lea_instruction(_to_view(cur, self), instruction=cmd.instruction)
        lea_id = new_id()
        valid_until = ensure_utc(cmd.valid_until) if cmd.valid_until else None
        self.lea_valid_until[cur.id] = valid_until
        acct = self.accounts[(cur.tenant_id, cur.account_id)]
        dec_due = notice_due(
            at, acct.has_digital_contact, digital_sla_minutes=self._cfg.notify.digital_sla_minutes
        )
        rel_at = at if target is HoldState.RELEASED else None
        interim = replace(
            cur,
            state=target,
            lea_instruction_id=lea_id,
            released_at=rel_at,
            release_reason=f"LEA {cmd.instruction.value}" if rel_at else None,
            version=cur.version + 1,
            updated_at=at,
        )
        nxt = compute_next_deadline(_to_view(interim, self))
        upd = replace(
            interim,
            next_deadline_at=nxt[0] if nxt else None,
            next_deadline_kind=nxt[1].value if nxt else None,
        )
        self.holds[(cur.tenant_id, cur.id)] = upd
        tpl = "HOLD_DECISION_REMOVED" if target is HoldState.RELEASED else "HOLD_LEA_DIRECTED"
        notice = self._queue_notice(_FakeNoticeSpec(upd, tpl, dec_due, at, cmd.authority, cmd.reference_no))
        self._append_event(
            cmd.actor,
            _FakeEvent(cur.id, cur.state.value, target.value, f"hold.lea.{cmd.instruction.value}", at),
        )
        return upd, [notice]

    async def get_hold(self, *, tenant_id: UUID, hold_id: UUID) -> HoldRecord | None:
        return self.holds.get((tenant_id, hold_id))

    async def list_holds(
        self, *, tenant_id: UUID, state: HoldState | None, limit: int, cursor: str | None
    ) -> Page[HoldRecord]:
        rows = [
            h for h in self.holds.values() if h.tenant_id == tenant_id and (state is None or h.state is state)
        ]
        rows.sort(key=lambda h: (h.created_at, h.id), reverse=True)
        if cursor is not None:
            cur_t, cur_id = decode_cursor(cursor, self._cursor_key)
            rows = [h for h in rows if (h.created_at, h.id) < (cur_t, cur_id)]
        items = rows[:limit]
        has_more = len(rows) > limit
        nxt = (
            encode_cursor(items[-1].created_at, items[-1].id, self._cursor_key)
            if has_more and items
            else None
        )
        return Page(items=items, next_cursor=nxt, has_more=has_more)

    async def get_hold_timeline(self, *, tenant_id: UUID, hold_id: UUID) -> list[HoldEventRecord]:
        self._get_or_404(tenant_id, hold_id)
        return list(self.events.get((tenant_id, hold_id), []))

    async def list_customer_notices(self, *, tenant_id: UUID, customer_ref: str) -> list[NoticeRecord]:
        matches = [
            acct.customer_id
            for acct in self.accounts.values()
            if acct.tenant_id == tenant_id and acct.customer_ref == customer_ref
        ]
        if not matches:
            msg = "Customer not found"
            raise NotFoundError(msg)
        cust_id = matches[0]
        rows = [n for n in self.notices.values() if n.tenant_id == tenant_id and n.customer_id == cust_id]
        rows.sort(key=lambda n: (n.created_at, n.id), reverse=True)
        return rows

    async def mark_notice_delivered(self, *, tenant_id: UUID, notice_id: UUID, at: datetime) -> None:
        n = self.notices.get((tenant_id, notice_id))
        if n is None:
            return
        at_utc = ensure_utc(at)
        self.notices[(tenant_id, notice_id)] = replace(
            n, sent_at=at_utc, delivery_status=NoticeDeliveryStatus.SIMULATED
        )
        if n.hold_id is not None and (tenant_id, n.hold_id) in self.holds:
            h = self.holds[(tenant_id, n.hold_id)]
            is_dec = n.template_id.startswith(("HOLD_DECISION", "HOLD_AUTO", "HOLD_LEA"))
            upd = replace(
                h,
                notified_at=at_utc if not is_dec else h.notified_at,
                decision_notified_at=at_utc if is_dec else h.decision_notified_at,
            )
            nxt = compute_next_deadline(_to_view(upd, self))
            self.holds[(tenant_id, h.id)] = replace(
                upd,
                next_deadline_at=nxt[0] if nxt else None,
                next_deadline_kind=nxt[1].value if nxt else None,
            )

    async def sweep_due_holds(self, *, now: datetime, limit: int = 100) -> int:
        now_utc = ensure_utc(now)
        due = [
            h for h in self.holds.values() if h.next_deadline_at is not None and h.next_deadline_at <= now_utc
        ]
        due.sort(key=lambda h: h.next_deadline_at or now_utc)
        processed = 0
        for h in due[:limit]:
            processed += 1
            sys_actor = HoldActor(h.tenant_id, ActorType.SYSTEM, "sweeper", None)
            cur = h
            if cur.notified_at is None and cur.notify_due_at is not None and cur.notify_due_at <= now_utc:
                self._add_breach(cur.tenant_id, cur.id, SopBreachKind.NOTICE_LATE, cur.notify_due_at, now_utc)
            if (
                cur.state is HoldState.ACTIVE_AWAITING_EXPLANATION
                and cur.explanation_due_at
                and cur.explanation_due_at <= now_utc
            ):
                eff = cur.explanation_due_at
                self._append_event(
                    sys_actor,
                    _FakeEvent(
                        cur.id,
                        cur.state.value,
                        HoldState.UNDER_REVIEW.value,
                        "hold.explanation_window_elapsed",
                        eff,
                    ),
                )
                cur = replace(cur, state=HoldState.UNDER_REVIEW, version=cur.version + 1)
            if (
                cur.state is HoldState.UNDER_REVIEW
                and cur.decision_due_at
                and cur.decision_due_at <= now_utc
                and (cur.max_expiry_at is None or cur.max_expiry_at > now_utc)
            ):
                self._add_breach(
                    cur.tenant_id, cur.id, SopBreachKind.DECISION_LATE, cur.decision_due_at, now_utc
                )
                self.decision_breach_logged.add(cur.id)
                self._append_event(
                    sys_actor,
                    _FakeEvent(
                        cur.id,
                        cur.state.value,
                        cur.state.value,
                        "hold.decision_deadline_breached",
                        cur.decision_due_at,
                    ),
                )
            if (
                cur.state is HoldState.CONTINUED_REPORTED
                and cur.auto_release_at
                and cur.auto_release_at <= now_utc
            ):
                eff = cur.auto_release_at
                self._append_event(
                    sys_actor,
                    _FakeEvent(
                        cur.id,
                        cur.state.value,
                        HoldState.AUTO_RELEASED.value,
                        "hold.auto_released_continuation",
                        eff,
                    ),
                )
                cur = replace(
                    cur,
                    state=HoldState.AUTO_RELEASED,
                    released_at=eff,
                    release_reason="auto_release",
                    next_deadline_at=None,
                    next_deadline_kind=None,
                    version=cur.version + 1,
                )
                self._queue_notice(
                    _FakeNoticeSpec(cur, "HOLD_AUTO_RELEASED", notice_due(now_utc, True), now_utc)
                )
            elif (
                cur.state
                in (
                    HoldState.ACTIVE_AWAITING_EXPLANATION,
                    HoldState.UNDER_REVIEW,
                    HoldState.CONTINUED_REPORTED,
                )
                and cur.max_expiry_at
                and cur.max_expiry_at <= now_utc
            ):
                eff = cur.max_expiry_at
                self._add_breach(cur.tenant_id, cur.id, SopBreachKind.HOLD_EXCEEDED_MAX, eff, now_utc)
                self._append_event(
                    sys_actor,
                    _FakeEvent(
                        cur.id,
                        cur.state.value,
                        HoldState.AUTO_RELEASED.value,
                        "hold.max_expiry_auto_released",
                        eff,
                    ),
                )
                cur = replace(
                    cur,
                    state=HoldState.AUTO_RELEASED,
                    released_at=eff,
                    release_reason="max_expiry",
                    next_deadline_at=None,
                    next_deadline_kind=None,
                    version=cur.version + 1,
                )
                self._queue_notice(
                    _FakeNoticeSpec(cur, "HOLD_AUTO_RELEASED", notice_due(now_utc, True), now_utc)
                )
            elif cur.state is HoldState.LEA_DIRECTED:
                vu = self.lea_valid_until.get(cur.id)
                if vu is not None and vu <= now_utc:
                    self._append_event(
                        sys_actor,
                        _FakeEvent(
                            cur.id,
                            cur.state.value,
                            HoldState.RELEASED.value,
                            "hold.lea_valid_until_expired",
                            vu,
                        ),
                    )
                    cur = replace(
                        cur,
                        state=HoldState.RELEASED,
                        released_at=vu,
                        release_reason="lea_expired",
                        next_deadline_at=None,
                        next_deadline_kind=None,
                        version=cur.version + 1,
                    )
            nxt = compute_next_deadline(_to_view(cur, self))
            cur = replace(
                cur,
                next_deadline_at=nxt[0] if nxt else None,
                next_deadline_kind=nxt[1].value if nxt else None,
            )
            self.holds[(cur.tenant_id, cur.id)] = cur
        return processed

    async def check_str_compliance(
        self, *, tenant_id: UUID, hold_id: UUID | None = None, case_id: UUID | None = None, at: datetime
    ) -> bool:
        h = self.holds.get((tenant_id, hold_id)) if hold_id else None
        target_case = case_id or (h.case_id if h else None)
        if target_case is not None and target_case in self.ready_str_case_ids:
            return True
        at_utc = ensure_utc(at)
        self._add_breach(tenant_id, hold_id, SopBreachKind.STR_MISSING_FOR_CONFIRMED_MULE, at_utc, at_utc)
        return False

    async def get_sop_mis(self, *, tenant_id: UUID, as_of: datetime) -> SopMisReport:
        holds = [h for h in self.holds.values() if h.tenant_id == tenant_id]
        breaches = [b for b in self.breaches.values() if b.tenant_id == tenant_id and b.resolved_at is None]
        return SopMisReport(
            tenant_id=tenant_id,
            as_of=ensure_utc(as_of),
            proposed_count=sum(1 for h in holds if h.state is HoldState.PROPOSED),
            pending_second_approval_count=sum(
                1 for h in holds if h.state is HoldState.PENDING_SECOND_APPROVAL
            ),
            active_amount_holds_count=sum(
                1 for h in holds if h.state in ACTIVE_HOLD_STATES and h.scope is HoldScope.AMOUNT
            ),
            active_amount_held_paise=sum(
                int(h.amount_paise or 0)
                for h in holds
                if h.state in ACTIVE_HOLD_STATES and h.scope is HoldScope.AMOUNT
            ),
            active_account_holds_count=sum(
                1 for h in holds if h.state in ACTIVE_HOLD_STATES and h.scope is HoldScope.ACCOUNT
            ),
            under_review_count=sum(1 for h in holds if h.state is HoldState.UNDER_REVIEW),
            continued_reported_count=sum(1 for h in holds if h.state is HoldState.CONTINUED_REPORTED),
            lea_directed_count=sum(1 for h in holds if h.state is HoldState.LEA_DIRECTED),
            released_count=sum(1 for h in holds if h.state is HoldState.RELEASED),
            auto_released_count=sum(1 for h in holds if h.state is HoldState.AUTO_RELEASED),
            open_breaches_count=len(breaches),
        )

    async def list_sop_breaches(
        self, *, tenant_id: UUID, limit: int, cursor: str | None
    ) -> Page[SopBreachRecord]:
        rows = [b for b in self.breaches.values() if b.tenant_id == tenant_id]
        rows.sort(key=lambda b: (b.detected_at, b.id), reverse=True)
        if cursor is not None:
            cur_t, cur_id = decode_cursor(cursor, self._cursor_key)
            rows = [b for b in rows if (b.detected_at, b.id) < (cur_t, cur_id)]
        items = rows[:limit]
        has_more = len(rows) > limit
        nxt = (
            encode_cursor(items[-1].detected_at, items[-1].id, self._cursor_key)
            if has_more and items
            else None
        )
        return Page(items=items, next_cursor=nxt, has_more=has_more)

    def _activate(
        self, cur: HoldRecord, actor: HoldActor, first_app: UUID | None, second_app: UUID | None, at: datetime
    ) -> tuple[HoldRecord, list[NoticeRecord]]:
        acct = self.accounts[(cur.tenant_id, cur.account_id)]
        snap = compute_activation_deadlines(
            placed_at=at,
            has_digital_contact=acct.has_digital_contact,
            account_closed_at=acct.closed_at,
            cfg=self._cfg,
        )
        upd = replace(
            cur,
            state=HoldState.ACTIVE_AWAITING_EXPLANATION,
            approved_by=first_app,
            approved_at=cur.approved_at or at,
            second_approved_by=second_app,
            second_approved_at=at if second_app else None,
            placed_at=snap.placed_at,
            notify_due_at=snap.notify_due_at,
            explanation_due_at=snap.explanation_due_at,
            decision_due_at=snap.decision_due_at,
            max_expiry_at=snap.max_expiry_at,
            retention_until=snap.retention_until,
            next_deadline_at=snap.next_deadline_at,
            next_deadline_kind=snap.next_deadline_kind.value,
            version=cur.version + 1,
            updated_at=at,
        )
        self.holds[(cur.tenant_id, cur.id)] = upd
        tpl = "HOLD_PLACED_AMOUNT" if cur.scope is HoldScope.AMOUNT else "HOLD_PLACED_ACCOUNT"
        notice = self._queue_notice(_FakeNoticeSpec(upd, tpl, snap.notify_due_at, at))
        self._append_event(actor, _FakeEvent(cur.id, cur.state.value, upd.state.value, "hold.activated", at))
        return upd, [notice]

    def _queue_notice(self, spec: _FakeNoticeSpec) -> NoticeRecord:
        h = spec.h
        acct = self.accounts[(h.tenant_id, h.account_id)]
        ren = render_hold_notice(
            self._renderer,
            params=HoldNoticeRenderInput(
                template_id=spec.template_id,
                language=acct.preferred_language,
                hold_ref=str(h.id),
                account_number=acct.account_number,
                amount_paise=h.amount_paise,
                reasons=h.reason_codes,
                nodal_officer=acct.nodal_officer,
                explanation_due_at=h.explanation_due_at,
                decided_at=h.decided_at,
                auto_release_at=h.auto_release_at,
                max_expiry_at=h.max_expiry_at,
                released_at=h.released_at,
                ncrp_ack_ref=h.ncrp_ack_ref,
                authority=spec.authority,
                reference_no=spec.reference_no,
            ),
        )
        nid = new_id()
        n = NoticeRecord(
            id=nid,
            tenant_id=h.tenant_id,
            customer_id=acct.customer_id,
            hold_id=h.id,
            decision_id=None,
            template_id=ren.template_id,
            template_version=ren.template_version,
            template_sha256=ren.template_sha256,
            language=ren.language,
            channel=NoticeChannel.IN_APP,
            body=ren.body,
            due_at=spec.due_at,
            sent_at=None,
            delivery_status=NoticeDeliveryStatus.QUEUED,
            created_at=spec.at,
        )
        self.notices[(h.tenant_id, nid)] = n
        self.outbox.append({"topic": "hold.notice_due", "hold_id": str(h.id), "notice_id": str(nid)})
        return n

    def _append_event(self, actor: HoldActor, spec: _FakeEvent) -> None:
        ev = HoldEventRecord(
            id=new_id(),
            tenant_id=actor.tenant_id,
            hold_id=spec.hold_id,
            from_state=spec.from_state,
            to_state=spec.to_state,
            event=spec.event,
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            effective_at=spec.eff,
            recorded_at=spec.eff,
            details=spec.details or {},
        )
        self.events.setdefault((actor.tenant_id, spec.hold_id), []).append(ev)

    def _add_breach(
        self,
        tenant_id: UUID,
        hold_id: UUID | None,
        kind: SopBreachKind,
        due_at: datetime,
        detected_at: datetime,
    ) -> None:
        bid = new_id()
        self.breaches[(tenant_id, bid)] = SopBreachRecord(
            id=bid,
            tenant_id=tenant_id,
            hold_id=hold_id,
            kind=kind,
            due_at=due_at,
            detected_at=detected_at,
            lag_seconds=int(max(0.0, (detected_at - due_at).total_seconds())),
            details={},
            resolved_at=None,
        )

    def _get_or_404(self, tenant_id: UUID, hold_id: UUID) -> HoldRecord:
        h = self.holds.get((tenant_id, hold_id))
        if h is None:
            msg = "Hold not found"
            raise NotFoundError(msg)
        return h


def _require_uid(actor: HoldActor) -> UUID:
    if actor.user_id is None:
        msg = "Human user identity required"
        raise SopViolationError(msg)
    return actor.user_id


def _to_view(h: HoldRecord, repo: InMemoryHoldsRepository) -> HoldView:
    return HoldView(
        id=h.id,
        scope=h.scope,
        amount_paise=h.amount_paise,
        basis=h.basis,
        state=h.state,
        proposed_by=h.proposed_by,
        approved_by=h.approved_by,
        second_approved_by=h.second_approved_by,
        placed_at=h.placed_at,
        notify_due_at=h.notify_due_at,
        notified_at=h.notified_at,
        explanation_due_at=h.explanation_due_at,
        explanation_received_at=h.explanation_received_at,
        decision_due_at=h.decision_due_at,
        decided_at=h.decided_at,
        decision=h.decision,
        decision_notify_due_at=h.decision_notify_due_at,
        decision_notified_at=h.decision_notified_at,
        reference_date=h.reference_date,
        auto_release_at=h.auto_release_at,
        max_expiry_at=h.max_expiry_at,
        lea_valid_until=repo.lea_valid_until.get(h.id),
        decision_breach_recorded=h.id in repo.decision_breach_logged,
    )
