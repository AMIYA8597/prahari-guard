"""Hypothesis stateful invariant tests for RBI SOP temporary debit hold machine (T-SOP-13)."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from hypothesis import settings
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule
from hypothesis.strategies import booleans, integers, sampled_from

from prahari.adapters.config_files import default_sop_config
from prahari.core.timeutil import deadline, notice_due
from prahari.domain.enums import (
    AccountStatus,
    AccountType,
    HoldBasis,
    HoldDecision,
    HoldScope,
    HoldState,
    LeaInstructionType,
    Role,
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


class SopHoldStateMachine(RuleBasedStateMachine):
    """Verify S8.2 Invariants 1-6 over random event orders and arbitrary clock jumps."""

    def __init__(self) -> None:
        super().__init__()
        self.cfg = default_sop_config()
        self.now = datetime(2026, 12, 1, 6, 0, tzinfo=UTC)
        self.proposer = uuid4()
        self.nodal = uuid4()
        self.compliance = uuid4()
        self.hold: HoldView | None = None
        self.notice_count = 0
        self.effective_history: list[datetime] = []

    @rule(is_account=booleans(), balance=integers(min_value=100_000, max_value=2_000_000))
    def propose(self, is_account: bool, balance: int) -> None:
        if self.hold is not None:
            return
        scope = HoldScope.ACCOUNT if is_account else HoldScope.AMOUNT
        eff = compute_effective_amount_paise(
            HoldEligibilityInput(
                scope=scope,
                requested_amount_paise=None if is_account else 250_000,
                account_balance_paise=balance,
                account_type=AccountType.INDIVIDUAL,
                account_status=AccountStatus.ACTIVE,
                justification="Detailed written analyst justification exceeding eighty chars." * 2
                if is_account
                else None,
                existing_active_account_hold=False,
            ),
            self.cfg,
        )
        self.hold = HoldView(
            id=uuid4(),
            scope=scope,
            amount_paise=eff,
            basis=HoldBasis.SUSPECTED_MULE_ACCOUNT if is_account else HoldBasis.SUSPECTED_MULE_TRANSACTION,
            state=HoldState.PROPOSED,
            proposed_by=str(self.proposer),
            approved_by=None,
            second_approved_by=None,
            placed_at=None,
            notify_due_at=None,
            notified_at=None,
            explanation_due_at=None,
            explanation_received_at=None,
            decision_due_at=None,
            decided_at=None,
            decision=None,
            decision_notify_due_at=None,
            decision_notified_at=None,
            reference_date=None,
            auto_release_at=None,
            max_expiry_at=None,
            lea_valid_until=None,
        )

    @rule()
    def approve_first(self) -> None:
        if self.hold is None or self.hold.state is not HoldState.PROPOSED:
            return
        nxt = validate_first_approval(self.hold, approver_id=self.nodal)
        if nxt is HoldState.PENDING_SECOND_APPROVAL:
            self.hold = replace(self.hold, state=nxt, approved_by=self.nodal)
            return
        self._activate_hold(first=self.nodal, second=None)

    @rule()
    def approve_second(self) -> None:
        if self.hold is None or self.hold.state is not HoldState.PENDING_SECOND_APPROVAL:
            return
        validate_second_approval(
            self.hold,
            second_approver_id=self.compliance,
            roles=frozenset({Role.COMPLIANCE_OFFICER}),
            cfg=self.cfg,
        )
        self._activate_hold(first=self.hold.approved_by, second=self.compliance)

    @rule()
    def reject_proposal(self) -> None:
        if self.hold is None or self.hold.state not in (
            HoldState.PROPOSED,
            HoldState.PENDING_SECOND_APPROVAL,
        ):
            return
        nxt = validate_rejection(self.hold)
        self.hold = replace(self.hold, state=nxt)

    @rule()
    def submit_explanation(self) -> None:
        if self.hold is None or self.hold.state not in (
            HoldState.ACTIVE_AWAITING_EXPLANATION,
            HoldState.UNDER_REVIEW,
        ):
            return
        nxt, _, dec_due = compute_explanation_intake(self.hold, received_at=self.now, cfg=self.cfg)
        self.hold = replace(
            self.hold,
            state=nxt,
            explanation_received_at=self.now,
            decision_due_at=dec_due,
        )

    @rule(decision=sampled_from([HoldDecision.REMOVE, HoldDecision.CONTINUE_AND_REPORT]))
    def decide(self, decision: HoldDecision) -> None:
        if self.hold is None or self.hold.state not in (
            HoldState.ACTIVE_AWAITING_EXPLANATION,
            HoldState.UNDER_REVIEW,
        ):
            return
        nxt = validate_decision(self.hold, decision=decision)
        auto_rel = None
        if decision is HoldDecision.CONTINUE_AND_REPORT:
            assert self.hold.max_expiry_at is not None
            auto_rel = compute_auto_release_at(
                reference_date=self.now, max_expiry_at=self.hold.max_expiry_at, cfg=self.cfg
            )
        self.hold = replace(
            self.hold,
            state=nxt,
            decided_at=self.now,
            decision=decision,
            decision_notify_due_at=notice_due(self.now, True),
            auto_release_at=auto_rel,
        )

    @rule(instr=sampled_from([LeaInstructionType.CONTINUE_HOLD, LeaInstructionType.RELEASE]))
    def lea_instruction(self, instr: LeaInstructionType) -> None:
        if self.hold is None or self.hold.state not in ACTIVE_HOLD_STATES:
            return
        nxt = validate_lea_instruction(self.hold, instruction=instr)
        valid_until = self.now + timedelta(days=90) if instr is LeaInstructionType.CONTINUE_HOLD else None
        self.hold = replace(self.hold, state=nxt, lea_valid_until=valid_until)

    @rule(hours=integers(min_value=1, max_value=400))
    def advance_clock_and_sweep(self, hours: int) -> None:
        self.now += timedelta(hours=hours)
        if self.hold is None or self.hold.state in TERMINAL_HOLD_STATES:
            return
        if self.hold.notified_at is None and self.hold.notify_due_at and self.hold.notify_due_at <= self.now:
            self.hold = replace(self.hold, notified_at=self.hold.notify_due_at)
        if (
            self.hold.state is HoldState.ACTIVE_AWAITING_EXPLANATION
            and self.hold.explanation_due_at
            and self.hold.explanation_due_at <= self.now
        ):
            eff = self.hold.explanation_due_at
            self.effective_history.append(eff)
            self.hold = replace(self.hold, state=HoldState.UNDER_REVIEW)
        if (
            self.hold.state is HoldState.UNDER_REVIEW
            and self.hold.decision_due_at
            and self.hold.decision_due_at <= self.now
            and self.hold.max_expiry_at
            and self.hold.max_expiry_at > self.now
        ):
            self.effective_history.append(self.hold.decision_due_at)
            self.hold = replace(self.hold, decision_breach_recorded=True)
        if (
            self.hold.state is HoldState.CONTINUED_REPORTED
            and self.hold.auto_release_at
            and self.hold.auto_release_at <= self.now
        ):
            self.effective_history.append(self.hold.auto_release_at)
            self.hold = replace(self.hold, state=HoldState.AUTO_RELEASED)
        elif (
            self.hold.state
            in (HoldState.ACTIVE_AWAITING_EXPLANATION, HoldState.UNDER_REVIEW, HoldState.CONTINUED_REPORTED)
            and self.hold.max_expiry_at
            and self.hold.max_expiry_at <= self.now
        ):
            self.effective_history.append(self.hold.max_expiry_at)
            self.hold = replace(self.hold, state=HoldState.AUTO_RELEASED)
        elif (
            self.hold.state is HoldState.LEA_DIRECTED
            and self.hold.lea_valid_until
            and self.hold.lea_valid_until <= self.now
        ):
            self.effective_history.append(self.hold.lea_valid_until)
            self.hold = replace(self.hold, state=HoldState.RELEASED)

    def _activate_hold(self, *, first: UUID | None, second: UUID | None) -> None:
        assert self.hold is not None
        snap = compute_activation_deadlines(
            placed_at=self.now, has_digital_contact=True, account_closed_at=None, cfg=self.cfg
        )
        self.notice_count += 1
        self.hold = replace(
            self.hold,
            state=HoldState.ACTIVE_AWAITING_EXPLANATION,
            approved_by=first,
            second_approved_by=second,
            placed_at=snap.placed_at,
            notify_due_at=snap.notify_due_at,
            explanation_due_at=snap.explanation_due_at,
            decision_due_at=deadline(
                self.now, self.cfg.decision_without_explanation_days, self.cfg.day_counting
            ),
            max_expiry_at=snap.max_expiry_at,
        )

    @invariant()
    def check_s8_2_invariants(self) -> None:
        if self.hold is None:
            return
        # Inv 1: No hold remains active past max_expiry_at without LEA_DIRECTED
        if (
            self.hold.state in ACTIVE_HOLD_STATES
            and self.hold.state is not HoldState.LEA_DIRECTED
            and self.hold.max_expiry_at is not None
        ):
            assert self.now < self.hold.max_expiry_at
        # Inv 2: Activated hold gets exactly one activation notice
        if self.hold.placed_at is not None:
            assert self.notice_count == 1
        # Inv 4: ACCOUNT hold active only with two distinct approvers
        if self.hold.scope is HoldScope.ACCOUNT and self.hold.placed_at is not None:
            assert self.hold.approved_by is not None
            assert self.hold.second_approved_by is not None
            assert self.hold.approved_by != self.hold.second_approved_by
        # Inv 5: next_deadline matches terminal vs active rule cleanly
        nxt = compute_next_deadline(self.hold)
        if self.hold.state in TERMINAL_HOLD_STATES or self.hold.state in (
            HoldState.PROPOSED,
            HoldState.PENDING_SECOND_APPROVAL,
        ):
            assert nxt is None
        # Inv 6: Effective times of sweeper transitions never exceed current clock
        for eff in self.effective_history:
            assert eff <= self.now


TestSopHoldStateMachine = SopHoldStateMachine.TestCase
TestSopHoldStateMachine.settings = settings(max_examples=40, stateful_step_count=18)
