"""Pure RBI Draft SOP temporary-debit-hold state machine and deadline logic (S8.2 + S9.10)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import StrEnum
from uuid import UUID

from prahari.core.errors import InvalidStateTransitionError, SopViolationError
from prahari.core.timeutil import date_ist, deadline, ensure_utc, notice_due, sod_ist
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
from prahari.domain.sop_config import SopConfig

TERMINAL_HOLD_STATES: frozenset[HoldState] = frozenset(
    {HoldState.REJECTED_PROPOSAL, HoldState.RELEASED, HoldState.AUTO_RELEASED}
)

ACTIVE_HOLD_STATES: frozenset[HoldState] = frozenset(
    {
        HoldState.ACTIVE_AWAITING_EXPLANATION,
        HoldState.UNDER_REVIEW,
        HoldState.CONTINUED_REPORTED,
        HoldState.LEA_DIRECTED,
    }
)


class HoldDeadlineKind(StrEnum):
    """Tracked next-deadline marker for `prahari.holds.next_deadline_kind`."""

    NOTICE_DUE = "NOTICE_DUE"
    EXPLANATION_WINDOW = "EXPLANATION_WINDOW"
    DECISION_DUE = "DECISION_DUE"
    DECISION_NOTICE_DUE = "DECISION_NOTICE_DUE"
    AUTO_RELEASE = "AUTO_RELEASE"
    MAX_EXPIRY = "MAX_EXPIRY"
    LEA_VALID_UNTIL = "LEA_VALID_UNTIL"


@dataclass(frozen=True, slots=True)
class HoldView:
    """Pure hold projection needed by SOP state transitions and deadline computations."""

    id: UUID
    scope: HoldScope
    amount_paise: int | None
    basis: HoldBasis
    state: HoldState
    proposed_by: str
    approved_by: UUID | None
    second_approved_by: UUID | None
    placed_at: datetime | None
    notify_due_at: datetime | None
    notified_at: datetime | None
    explanation_due_at: datetime | None
    explanation_received_at: datetime | None
    decision_due_at: datetime | None
    decided_at: datetime | None
    decision: HoldDecision | None
    decision_notify_due_at: datetime | None
    decision_notified_at: datetime | None
    reference_date: datetime | None
    auto_release_at: datetime | None
    max_expiry_at: datetime | None
    lea_valid_until: datetime | None
    decision_breach_recorded: bool = False
    # Set once the matching SOP breach row exists, so a missed notice deadline is
    # recorded exactly once and stops being re-selected as the next deadline.
    notice_breach_recorded: bool = False
    decision_notice_breach_recorded: bool = False


@dataclass(frozen=True, slots=True)
class HoldDeadlineSnapshot:
    """Deadlines derived at hold activation time `t0 = placed_at`."""

    placed_at: datetime
    notify_due_at: datetime
    explanation_due_at: datetime
    decision_due_at: datetime
    max_expiry_at: datetime
    retention_until: date
    next_deadline_at: datetime
    next_deadline_kind: HoldDeadlineKind


_MASK_VISIBLE_TAIL = 4


@dataclass(frozen=True, slots=True)
class HoldEligibilityInput:
    """Validated account + proposal attributes checked against SOP rules (I-08/I-09/I-10)."""

    scope: HoldScope
    requested_amount_paise: int | None
    account_balance_paise: int
    account_type: AccountType
    account_status: AccountStatus
    justification: str | None
    existing_active_account_hold: bool


def mask_account_number(account_number: str) -> str:
    """Mask all but last 4 characters of an account number for customer notices."""
    cleaned = account_number.strip()
    if len(cleaned) <= _MASK_VISIBLE_TAIL:
        return "XXXX"
    return f"XXXX{cleaned[-_MASK_VISIBLE_TAIL:]}"


def compute_effective_amount_paise(inp: HoldEligibilityInput, cfg: SopConfig) -> int | None:
    """Validate SOP proposal rules (I-08/I-09/I-10) and return effective hold amount."""
    if inp.account_status is AccountStatus.CLOSED:
        msg = "Cannot place a temporary debit hold on a CLOSED account"
        raise SopViolationError(msg)
    if inp.account_type in cfg.excluded_account_types:
        msg = f"Account type {inp.account_type.value} is excluded from SOP temporary mule holds"
        raise SopViolationError(msg)

    if inp.scope is HoldScope.AMOUNT:
        if inp.requested_amount_paise is None or inp.requested_amount_paise < cfg.min_amount_paise:
            msg = f"Amount-level SOP hold requires requested amount >= {cfg.min_amount_paise} paise"
            raise SopViolationError(msg)
        # I-08: cap amount-level hold at current available balance; reject if effective < min threshold.
        effective = min(inp.requested_amount_paise, max(0, inp.account_balance_paise))
        if effective < cfg.min_amount_paise:
            msg = (
                f"Effective recoverable balance ({effective} paise) is below SOP threshold "
                f"({cfg.min_amount_paise} paise)"
            )
            raise SopViolationError(msg)
        return effective

    if inp.existing_active_account_hold:
        msg = "At most one non-terminal ACCOUNT-level hold may exist per account"
        raise SopViolationError(msg)
    min_chars = cfg.account_level.min_justification_chars
    if not inp.justification or len(inp.justification.strip()) < min_chars:
        msg = f"ACCOUNT-level hold requires written justification of at least {min_chars} characters"
        raise SopViolationError(msg)
    if inp.requested_amount_paise is not None:
        msg = "ACCOUNT-level hold must not specify amount_paise"
        raise SopViolationError(msg)
    return None


def _add_years_no_shorter(d: date, years: int) -> date:
    """Add calendar years; 29 Feb maps to 1 Mar so statutory retention is never cut short."""
    try:
        return d.replace(year=d.year + years)
    except ValueError:  # 29 Feb into a non-leap year
        return date(d.year + years, 3, 1)


def compute_retention_until(
    *,
    placed_at: datetime,
    account_closed_at: datetime | None,
    cfg: SopConfig,
) -> date:
    """Compute statutory retention date per I-07 (5y from hold or 10y from closure)."""
    hold_date = date_ist(placed_at)
    from_hold = _add_years_no_shorter(hold_date, cfg.retention.years_from_hold)
    if account_closed_at is None:
        return from_hold
    close_date = date_ist(account_closed_at)
    from_close = _add_years_no_shorter(close_date, cfg.retention.years_from_account_closure)
    return max(from_hold, from_close) if cfg.retention.rule == "MAX" else min(from_hold, from_close)


def compute_activation_deadlines(
    *,
    placed_at: datetime,
    has_digital_contact: bool,
    account_closed_at: datetime | None,
    cfg: SopConfig,
) -> HoldDeadlineSnapshot:
    """Compute all SOP deadlines at `t0 = placed_at`."""
    t0 = ensure_utc(placed_at)
    notify_at = notice_due(t0, has_digital_contact, digital_sla_minutes=cfg.notify.digital_sla_minutes)
    exp_due = deadline(t0, cfg.explanation_window_days, cfg.day_counting)
    dec_due = deadline(t0, cfg.decision_without_explanation_days, cfg.day_counting)
    max_exp = deadline(t0, cfg.max_hold_days, cfg.day_counting)
    ret_until = compute_retention_until(placed_at=t0, account_closed_at=account_closed_at, cfg=cfg)
    first_at, first_kind = min(
        [
            (notify_at, HoldDeadlineKind.NOTICE_DUE),
            (exp_due, HoldDeadlineKind.EXPLANATION_WINDOW),
            (max_exp, HoldDeadlineKind.MAX_EXPIRY),
        ],
        key=lambda item: item[0],
    )
    return HoldDeadlineSnapshot(
        placed_at=t0,
        notify_due_at=notify_at,
        explanation_due_at=exp_due,
        decision_due_at=dec_due,
        max_expiry_at=max_exp,
        retention_until=ret_until,
        next_deadline_at=first_at,
        next_deadline_kind=first_kind,
    )


def compute_auto_release_at(
    *,
    reference_date: datetime,
    max_expiry_at: datetime,
    cfg: SopConfig,
) -> datetime:
    """Compute I-06 auto-release instant (`min(sod_ist(date_ist(r) + 31), max_expiry_at)`)."""
    r_utc = ensure_utc(reference_date)
    max_utc = ensure_utc(max_expiry_at)
    if cfg.day_counting.value == "CALENDAR_DAYS_IST":
        candidate = sod_ist(date_ist(r_utc) + timedelta(days=cfg.auto_release_on_day))
    else:
        candidate = r_utc + timedelta(days=cfg.auto_release_on_day - 1)
    return min(candidate, max_utc)


def _state_deadlines(h: HoldView) -> list[tuple[datetime, HoldDeadlineKind]]:
    pairs: dict[HoldState, list[tuple[datetime | None, HoldDeadlineKind]]] = {
        HoldState.ACTIVE_AWAITING_EXPLANATION: [
            (h.explanation_due_at, HoldDeadlineKind.EXPLANATION_WINDOW),
            (h.max_expiry_at, HoldDeadlineKind.MAX_EXPIRY),
        ],
        HoldState.UNDER_REVIEW: [
            (
                None if h.decision_breach_recorded else h.decision_due_at,
                HoldDeadlineKind.DECISION_DUE,
            ),
            (h.max_expiry_at, HoldDeadlineKind.MAX_EXPIRY),
        ],
        HoldState.CONTINUED_REPORTED: [
            (h.auto_release_at, HoldDeadlineKind.AUTO_RELEASE),
            (h.max_expiry_at, HoldDeadlineKind.MAX_EXPIRY),
        ],
        HoldState.LEA_DIRECTED: [(h.lea_valid_until, HoldDeadlineKind.LEA_VALID_UNTIL)],
    }
    return [(dt, kind) for dt, kind in pairs.get(h.state, ()) if dt is not None]


def compute_next_deadline(h: HoldView) -> tuple[datetime, HoldDeadlineKind] | None:
    """Return earliest unsatisfied SOP deadline for the current state (Invariant 5)."""
    if h.state in TERMINAL_HOLD_STATES or h.state in (HoldState.PROPOSED, HoldState.PENDING_SECOND_APPROVAL):
        return None

    candidates: list[tuple[datetime, HoldDeadlineKind]] = []
    if h.notified_at is None and h.notify_due_at is not None and not h.notice_breach_recorded:
        candidates.append((h.notify_due_at, HoldDeadlineKind.NOTICE_DUE))
    if (
        h.decision_notified_at is None
        and h.decision_notify_due_at is not None
        and not h.decision_notice_breach_recorded
    ):
        candidates.append((h.decision_notify_due_at, HoldDeadlineKind.DECISION_NOTICE_DUE))
    candidates.extend(_state_deadlines(h))

    return min(candidates, key=lambda item: item[0]) if candidates else None


def _matches_actor_user(recorded: str, user_id: UUID) -> bool:
    raw = str(user_id)
    return recorded in (raw, f"user:{raw}")


def validate_first_approval(h: HoldView, *, approver_id: UUID) -> HoldState:
    """Validate first approval transition (`PROPOSED -> ACTIVE | PENDING_SECOND_APPROVAL`)."""
    if h.state is not HoldState.PROPOSED:
        msg = f"Hold {h.id} cannot be approved from state {h.state.value}"
        raise InvalidStateTransitionError(msg)
    if _matches_actor_user(h.proposed_by, approver_id):
        msg = "Approver must be distinct from the hold proposer"
        raise SopViolationError(msg)
    if h.scope is HoldScope.ACCOUNT:
        return HoldState.PENDING_SECOND_APPROVAL
    return HoldState.ACTIVE_AWAITING_EXPLANATION


def validate_second_approval(
    h: HoldView,
    *,
    second_approver_id: UUID,
    roles: frozenset[Role],
    cfg: SopConfig,
) -> HoldState:
    """Validate second-approver transition for ACCOUNT holds (Invariant 4, I-10)."""
    if h.state is not HoldState.PENDING_SECOND_APPROVAL or h.scope is not HoldScope.ACCOUNT:
        msg = f"Hold {h.id} does not await second approval (state={h.state.value}, scope={h.scope.value})"
        raise InvalidStateTransitionError(msg)
    required_role = cfg.account_level.second_approver_role
    if required_role not in roles:
        msg = f"Second approval requires role {required_role.value}"
        raise SopViolationError(msg)
    if _matches_actor_user(h.proposed_by, second_approver_id) or second_approver_id == h.approved_by:
        msg = "Second approver must be distinct from proposer and first approver"
        raise SopViolationError(msg)
    return HoldState.ACTIVE_AWAITING_EXPLANATION


def validate_rejection(h: HoldView) -> HoldState:
    """Validate hold proposal rejection (`PROPOSED | PENDING_SECOND_APPROVAL -> REJECTED_PROPOSAL`)."""
    if h.state not in (HoldState.PROPOSED, HoldState.PENDING_SECOND_APPROVAL):
        msg = f"Hold {h.id} cannot be rejected from state {h.state.value}"
        raise InvalidStateTransitionError(msg)
    return HoldState.REJECTED_PROPOSAL


def compute_explanation_intake(
    h: HoldView,
    *,
    received_at: datetime,
    cfg: SopConfig,
) -> tuple[HoldState, bool, datetime | None]:
    """Handle explanation arrival (I-03). Returns `(new_state, is_late, new_decision_due_at)`."""
    if h.state in TERMINAL_HOLD_STATES or h.state not in (
        HoldState.ACTIVE_AWAITING_EXPLANATION,
        HoldState.UNDER_REVIEW,
    ):
        msg = f"Cannot record explanation while hold is in state {h.state.value}"
        raise InvalidStateTransitionError(msg)
    recv_utc = ensure_utc(received_at)
    is_late = h.explanation_due_at is not None and recv_utc > h.explanation_due_at
    if is_late and cfg.late_explanation_policy == "REJECT":
        msg = "Explanation submitted past the 20-day SOP window"
        raise SopViolationError(msg)
    # Only the first on-time explanation starts the decision clock. A follow-up document must
    # not push an already-running (or already-breached) decision deadline later.
    new_dec_due = (
        h.decision_due_at
        if is_late or h.explanation_received_at is not None
        else deadline(recv_utc, cfg.decision_after_explanation_days, cfg.day_counting)
    )
    return HoldState.UNDER_REVIEW, is_late, new_dec_due


def validate_decision(
    h: HoldView,
    *,
    decision: HoldDecision,
) -> HoldState:
    """Validate formal SOP decision (`ACTIVE_AWAITING_EXPLANATION | UNDER_REVIEW -> target`)."""
    if h.state not in (HoldState.ACTIVE_AWAITING_EXPLANATION, HoldState.UNDER_REVIEW):
        msg = f"Cannot decide hold from state {h.state.value}"
        raise InvalidStateTransitionError(msg)
    if decision is HoldDecision.REMOVE:
        return HoldState.RELEASED
    if decision is HoldDecision.CONTINUE_AND_REPORT:
        return HoldState.CONTINUED_REPORTED
    return HoldState.LEA_DIRECTED


def validate_lea_instruction(
    h: HoldView,
    *,
    instruction: LeaInstructionType,
) -> HoldState:
    """Validate LEA instruction transition over active/continued holds."""
    if h.state not in ACTIVE_HOLD_STATES:
        msg = f"Cannot apply LEA instruction while hold is in state {h.state.value}"
        raise InvalidStateTransitionError(msg)
    if instruction is LeaInstructionType.RELEASE:
        return HoldState.RELEASED
    return HoldState.LEA_DIRECTED
