"""Pure Payment Intervention State Machine (S8.1)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Final

from prahari.core.errors import InvalidStateTransitionError
from prahari.domain.enums import DecisionAction, PaymentState


class PaymentEvent(StrEnum):
    """Transitions defined by S8.1."""

    CUSTOMER_CANCEL = "customer_cancel"
    DEADLINE_RELEASE = "deadline_release"
    TRUSTED_CONFIRM = "trusted_confirm"
    TRUSTED_REJECT = "trusted_reject"
    DEADLINE_EXPIRE = "deadline_expire"
    ANALYST_RELEASE = "analyst_release"
    ANALYST_DECLINE = "analyst_decline"
    OUTCOME_EXECUTED = "outcome_executed"
    OUTCOME_FAILED = "outcome_failed"


TERMINAL_PAYMENT_STATES: Final[frozenset[PaymentState]] = frozenset(
    {
        PaymentState.DECLINED,
        PaymentState.CANCELLED,
        PaymentState.EXPIRED,
        PaymentState.EXECUTED,
        PaymentState.FAILED,
    }
)


@dataclass(frozen=True, slots=True)
class InitialPaymentSchedule:
    """Derived initial state and deadlines immediately after scoring."""

    state: PaymentState
    release_at: datetime | None
    confirm_expires_at: datetime | None
    next_deadline_at: datetime | None


@dataclass(frozen=True, slots=True)
class InitialScheduleInput:
    """Decision timing inputs for deriving initial payment state."""

    action: DecisionAction
    obligations: Sequence[str]
    decided_at: datetime
    delay_seconds: int | None
    confirm_ttl_seconds: int
    review_sla_seconds: int = 7200


@dataclass(frozen=True, slots=True)
class PaymentTransitionInput:
    """Current payment state, deadlines, and event to apply."""

    current_state: PaymentState
    event: PaymentEvent
    now: datetime
    release_at: datetime | None
    confirm_expires_at: datetime | None
    has_delay_obligation: bool
    # Review SLA deadline for UNDER_REVIEW (the row's `next_deadline_at`).
    review_due_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class PaymentTransitionResult:
    """Result of applying a validated S8.1 state transition."""

    from_state: PaymentState
    to_state: PaymentState
    release_at: datetime | None
    confirm_expires_at: datetime | None
    next_deadline_at: datetime | None
    side_effect: str


def initial_payment_state(params: InitialScheduleInput) -> InitialPaymentSchedule:
    """Derive S8.1 initial PaymentState and deadline timestamps from decision action/obligations."""
    if params.action is DecisionAction.DECLINE:
        return InitialPaymentSchedule(PaymentState.DECLINED, None, None, None)
    if params.action is DecisionAction.HOLD_FOR_REVIEW:
        return InitialPaymentSchedule(
            PaymentState.UNDER_REVIEW,
            None,
            None,
            params.decided_at + timedelta(seconds=params.review_sla_seconds),
        )
    if params.action is DecisionAction.TRUSTED_CONFIRM or "TRUSTED_CONFIRM" in params.obligations:
        expires = params.decided_at + timedelta(seconds=params.confirm_ttl_seconds)
        rel = params.decided_at + timedelta(seconds=params.delay_seconds) if params.delay_seconds else None
        return InitialPaymentSchedule(
            PaymentState.AWAITING_TRUSTED_CONFIRMATION,
            rel,
            expires,
            expires,
        )
    if params.action is DecisionAction.DELAY or "DELAY" in params.obligations:
        rel = params.decided_at + timedelta(seconds=params.delay_seconds or 3600)
        return InitialPaymentSchedule(PaymentState.DELAYED, rel, None, rel)
    return InitialPaymentSchedule(PaymentState.APPROVED, None, None, None)


def _transition_delayed(
    event: PaymentEvent,
    now: datetime,
    release_at: datetime | None,
    confirm_expires_at: datetime | None,  # noqa: ARG001
    has_delay_obligation: bool,  # noqa: ARG001
) -> PaymentTransitionResult:
    if event is PaymentEvent.CUSTOMER_CANCEL:
        if release_at is not None and now >= release_at:
            msg = "Delay window already elapsed; cancellation not permitted"
            raise InvalidStateTransitionError(msg)
        return PaymentTransitionResult(
            PaymentState.DELAYED,
            PaymentState.CANCELLED,
            release_at,
            None,
            None,
            "notice.PAYMENT_CANCELLED",
        )
    if event is PaymentEvent.DEADLINE_RELEASE:
        if release_at is None or now < release_at:
            msg = "Release deadline has not been reached yet"
            raise InvalidStateTransitionError(msg)
        return PaymentTransitionResult(
            PaymentState.DELAYED,
            PaymentState.APPROVED,
            release_at,
            None,
            None,
            "webhook.payment.released",
        )
    msg = f"Event {event} is not valid in state {PaymentState.DELAYED}"
    raise InvalidStateTransitionError(msg)


def _transition_awaiting_confirm(
    event: PaymentEvent,
    now: datetime,
    release_at: datetime | None,
    confirm_expires_at: datetime | None,
    has_delay_obligation: bool,
) -> PaymentTransitionResult:
    if event is PaymentEvent.TRUSTED_CONFIRM:
        if confirm_expires_at is not None and now >= confirm_expires_at:
            msg = "Trusted confirmation window expired"
            raise InvalidStateTransitionError(msg)
        if has_delay_obligation and release_at is not None and now < release_at:
            return PaymentTransitionResult(
                PaymentState.AWAITING_TRUSTED_CONFIRMATION,
                PaymentState.DELAYED,
                release_at,
                confirm_expires_at,
                release_at,
                "event.trusted_confirmed",
            )
        return PaymentTransitionResult(
            PaymentState.AWAITING_TRUSTED_CONFIRMATION,
            PaymentState.APPROVED,
            None,
            confirm_expires_at,
            None,
            "event.trusted_confirmed",
        )
    if event is PaymentEvent.TRUSTED_REJECT:
        if confirm_expires_at is not None and now >= confirm_expires_at:
            msg = "Trusted confirmation window expired"
            raise InvalidStateTransitionError(msg)
        return PaymentTransitionResult(
            PaymentState.AWAITING_TRUSTED_CONFIRMATION,
            PaymentState.DECLINED,
            None,
            confirm_expires_at,
            None,
            "notice.trusted_rejected",
        )
    if event is PaymentEvent.DEADLINE_EXPIRE:
        if confirm_expires_at is None or now < confirm_expires_at:
            msg = "Confirmation expiry deadline not reached yet"
            raise InvalidStateTransitionError(msg)
        return PaymentTransitionResult(
            PaymentState.AWAITING_TRUSTED_CONFIRMATION,
            PaymentState.EXPIRED,
            None,
            confirm_expires_at,
            None,
            "notice.payment_expired",
        )
    msg = f"Event {event} is not valid in state {PaymentState.AWAITING_TRUSTED_CONFIRMATION}"
    raise InvalidStateTransitionError(msg)


def _transition_under_review(
    event: PaymentEvent,
    now: datetime,  # noqa: ARG001
    release_at: datetime | None,  # noqa: ARG001
    confirm_expires_at: datetime | None,  # noqa: ARG001
    has_delay_obligation: bool,  # noqa: ARG001
) -> PaymentTransitionResult:
    if event is PaymentEvent.ANALYST_RELEASE:
        return PaymentTransitionResult(
            PaymentState.UNDER_REVIEW,
            PaymentState.APPROVED,
            None,
            None,
            None,
            "webhook.payment.released",
        )
    if event is PaymentEvent.ANALYST_DECLINE:
        return PaymentTransitionResult(
            PaymentState.UNDER_REVIEW,
            PaymentState.DECLINED,
            None,
            None,
            None,
            "webhook.payment.declined",
        )
    msg = f"Event {event} is not valid in state {PaymentState.UNDER_REVIEW}"
    raise InvalidStateTransitionError(msg)


def _transition_approved(
    event: PaymentEvent,
    now: datetime,  # noqa: ARG001
    release_at: datetime | None,  # noqa: ARG001
    confirm_expires_at: datetime | None,  # noqa: ARG001
    has_delay_obligation: bool,  # noqa: ARG001
) -> PaymentTransitionResult:
    if event is PaymentEvent.OUTCOME_EXECUTED:
        return PaymentTransitionResult(
            PaymentState.APPROVED,
            PaymentState.EXECUTED,
            None,
            None,
            None,
            "features.record_executed",
        )
    if event is PaymentEvent.OUTCOME_FAILED:
        return PaymentTransitionResult(
            PaymentState.APPROVED,
            PaymentState.FAILED,
            None,
            None,
            None,
            "none",
        )
    msg = f"Event {event} is not valid in state {PaymentState.APPROVED}"
    raise InvalidStateTransitionError(msg)


_StateHandler = Callable[
    [PaymentEvent, datetime, datetime | None, datetime | None, bool],
    PaymentTransitionResult,
]

_TRANSITION_HANDLERS: Final[dict[PaymentState, _StateHandler]] = {
    PaymentState.DELAYED: _transition_delayed,
    PaymentState.AWAITING_TRUSTED_CONFIRMATION: _transition_awaiting_confirm,
    PaymentState.UNDER_REVIEW: _transition_under_review,
    PaymentState.APPROVED: _transition_approved,
}


def _expire_unreviewed(params: PaymentTransitionInput) -> PaymentTransitionResult:
    """Review SLA elapsed without an analyst decision: fail closed.

    Funds held for review are never released without a human decision, so an
    unreviewed payment expires (the payer can retry) instead of being approved.
    """
    if params.review_due_at is None or params.now < params.review_due_at:
        msg = "Review SLA deadline not reached yet"
        raise InvalidStateTransitionError(msg)
    return PaymentTransitionResult(
        PaymentState.UNDER_REVIEW,
        PaymentState.EXPIRED,
        None,
        None,
        None,
        "notice.payment_expired",
    )


def apply_payment_transition(params: PaymentTransitionInput) -> PaymentTransitionResult:
    """Validate and apply an S8.1 payment transition; raises 409 InvalidStateTransitionError."""
    if params.current_state in TERMINAL_PAYMENT_STATES:
        msg = f"Cannot apply {params.event} from terminal state {params.current_state}"
        raise InvalidStateTransitionError(msg)
    if params.current_state is PaymentState.UNDER_REVIEW and params.event is PaymentEvent.DEADLINE_EXPIRE:
        return _expire_unreviewed(params)
    handler = _TRANSITION_HANDLERS.get(params.current_state)
    if handler is None:
        msg = f"Event {params.event} is not valid in state {params.current_state}"
        raise InvalidStateTransitionError(msg)
    return handler(
        params.event,
        params.now,
        params.release_at,
        params.confirm_expires_at,
        params.has_delay_obligation,
    )
