"""Unit tests for RBI SOP configuration, hold deadlines, state guards, and notices (T-SOP-01..16)."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest

from prahari.adapters.config_files import default_sop_config
from prahari.adapters.notify.notices import HoldNoticeRenderInput, NoticeRenderer, render_hold_notice
from prahari.core.errors import InvalidStateTransitionError, SopViolationError
from prahari.core.timeutil import IST, DayCounting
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
    HoldDeadlineKind,
    HoldEligibilityInput,
    HoldView,
    compute_activation_deadlines,
    compute_auto_release_at,
    compute_effective_amount_paise,
    compute_explanation_intake,
    compute_next_deadline,
    compute_retention_until,
    mask_account_number,
    validate_decision,
    validate_first_approval,
    validate_lea_instruction,
    validate_rejection,
    validate_second_approval,
)


def test_sop_notice_slas_and_ist_midnight_boundaries() -> None:
    """T-SOP-01 & T-SOP-02: digital 5m SLA vs non-digital EOD next IST day across midnight."""
    cfg = default_sop_config()
    # 2026-12-04 23:59:00 IST == 18:29:00 UTC
    t_late_ist = datetime(2026, 12, 4, 18, 29, 0, tzinfo=UTC)
    snap_dig = compute_activation_deadlines(
        placed_at=t_late_ist, has_digital_contact=True, account_closed_at=None, cfg=cfg
    )
    assert snap_dig.notify_due_at == t_late_ist + timedelta(minutes=5)

    snap_nondig = compute_activation_deadlines(
        placed_at=t_late_ist, has_digital_contact=False, account_closed_at=None, cfg=cfg
    )
    # Next IST date after Dec 4 is Dec 5 -> 2026-12-05 23:59:59.999 IST
    assert snap_nondig.notify_due_at.astimezone(IST).date().isoformat() == "2026-12-05"
    assert snap_nondig.notify_due_at.astimezone(IST).hour == 23
    assert snap_nondig.notify_due_at.astimezone(IST).minute == 59

    # 2026-12-05 00:01:00 IST -> next IST date is Dec 6
    t_early_ist = datetime(2026, 12, 4, 18, 31, 0, tzinfo=UTC)
    snap_early = compute_activation_deadlines(
        placed_at=t_early_ist, has_digital_contact=False, account_closed_at=None, cfg=cfg
    )
    assert snap_early.notify_due_at.astimezone(IST).date().isoformat() == "2026-12-06"


def test_explanation_day5_and_late_day25_and_continuation_caps() -> None:
    """T-SOP-03, T-SOP-04, T-SOP-07, T-SOP-08: explanation, continuation day 31 & day 60 cap."""
    cfg = default_sop_config()
    t0 = datetime(2026, 12, 1, 5, 0, 0, tzinfo=UTC)  # Dec 1 10:30 IST
    snap = compute_activation_deadlines(
        placed_at=t0, has_digital_contact=True, account_closed_at=None, cfg=cfg
    )
    view = HoldView(
        id=uuid4(),
        scope=HoldScope.AMOUNT,
        amount_paise=500_000,
        basis=HoldBasis.SUSPECTED_MULE_TRANSACTION,
        state=HoldState.ACTIVE_AWAITING_EXPLANATION,
        proposed_by="analyst",
        approved_by=uuid4(),
        second_approved_by=None,
        placed_at=snap.placed_at,
        notify_due_at=snap.notify_due_at,
        notified_at=t0 + timedelta(minutes=2),
        explanation_due_at=snap.explanation_due_at,
        explanation_received_at=None,
        decision_due_at=snap.decision_due_at,
        decided_at=None,
        decision=None,
        decision_notify_due_at=None,
        decision_notified_at=None,
        reference_date=None,
        auto_release_at=None,
        max_expiry_at=snap.max_expiry_at,
        lea_valid_until=None,
    )

    # T-SOP-03: Explanation on day 5 -> decision due end of day 15 IST
    t_day5 = t0 + timedelta(days=5)
    st, late, dec_due = compute_explanation_intake(view, received_at=t_day5, cfg=cfg)
    assert st is HoldState.UNDER_REVIEW
    assert late is False
    assert dec_due is not None
    assert dec_due.astimezone(IST).date().isoformat() == "2026-12-16"

    # T-SOP-04: Late explanation on day 25 -> accepted as late, deadline stays day 30
    t_day25 = t0 + timedelta(days=25)
    st_l, is_late, dec_due_l = compute_explanation_intake(view, received_at=t_day25, cfg=cfg)
    assert st_l is HoldState.UNDER_REVIEW
    assert is_late is True
    assert dec_due_l == snap.decision_due_at

    # A follow-up document after the first on-time explanation must not move the deadline.
    reviewing = replace(
        view, state=HoldState.UNDER_REVIEW, explanation_received_at=t_day5, decision_due_at=dec_due
    )
    _, _, dec_due_again = compute_explanation_intake(reviewing, received_at=t0 + timedelta(days=8), cfg=cfg)
    assert dec_due_again == dec_due

    # T-SOP-07: CONTINUE_AND_REPORT on day 12 (Dec 13) -> start of day 43 (Jan 13)
    ref12 = t0 + timedelta(days=12)
    auto12 = compute_auto_release_at(reference_date=ref12, max_expiry_at=snap.max_expiry_at, cfg=cfg)
    assert auto12.astimezone(IST).date().isoformat() == "2027-01-13"
    assert auto12.astimezone(IST).hour == 0

    # T-SOP-08: Continuation late on day 45 -> capped at day 60 max_expiry_at
    ref45 = t0 + timedelta(days=45)
    auto45 = compute_auto_release_at(reference_date=ref45, max_expiry_at=snap.max_expiry_at, cfg=cfg)
    assert auto45 == snap.max_expiry_at


def test_sop_proposal_eligibility_and_two_person_account_rule() -> None:
    """T-SOP-10 & T-SOP-11: threshold, balance cap, excluded types, distinct approvers."""
    cfg = default_sop_config()
    # Cap at balance (I-08)
    eff = compute_effective_amount_paise(
        HoldEligibilityInput(
            scope=HoldScope.AMOUNT,
            requested_amount_paise=500_000,
            account_balance_paise=320_000,
            account_type=AccountType.INDIVIDUAL,
            account_status=AccountStatus.ACTIVE,
            justification=None,
            existing_active_account_hold=False,
        ),
        cfg,
    )
    assert eff == 320_000

    # Below Rs 1,000 or excluded account rejected
    with pytest.raises(SopViolationError):
        compute_effective_amount_paise(
            HoldEligibilityInput(
                scope=HoldScope.AMOUNT,
                requested_amount_paise=99_999,
                account_balance_paise=500_000,
                account_type=AccountType.INDIVIDUAL,
                account_status=AccountStatus.ACTIVE,
                justification=None,
                existing_active_account_hold=False,
            ),
            cfg,
        )
    with pytest.raises(SopViolationError):
        compute_effective_amount_paise(
            HoldEligibilityInput(
                scope=HoldScope.AMOUNT,
                requested_amount_paise=200_000,
                account_balance_paise=500_000,
                account_type=AccountType.NODAL,
                account_status=AccountStatus.ACTIVE,
                justification=None,
                existing_active_account_hold=False,
            ),
            cfg,
        )
    with pytest.raises(SopViolationError):
        compute_effective_amount_paise(
            HoldEligibilityInput(
                scope=HoldScope.AMOUNT,
                requested_amount_paise=200_000,
                account_balance_paise=500_000,
                account_type=AccountType.INDIVIDUAL,
                account_status=AccountStatus.CLOSED,
                justification=None,
                existing_active_account_hold=False,
            ),
            cfg,
        )

    # ACCOUNT hold short justification & duplicate active guard
    with pytest.raises(SopViolationError):
        compute_effective_amount_paise(
            HoldEligibilityInput(
                scope=HoldScope.ACCOUNT,
                requested_amount_paise=None,
                account_balance_paise=0,
                account_type=AccountType.INDIVIDUAL,
                account_status=AccountStatus.ACTIVE,
                justification="too short",
                existing_active_account_hold=False,
            ),
            cfg,
        )
    assert (
        compute_effective_amount_paise(
            HoldEligibilityInput(
                scope=HoldScope.ACCOUNT,
                requested_amount_paise=None,
                account_balance_paise=0,
                account_type=AccountType.INDIVIDUAL,
                account_status=AccountStatus.ACTIVE,
                justification="X" * 90,
                existing_active_account_hold=False,
            ),
            cfg,
        )
        is None
    )

    # Distinct approvers + Compliance Officer role on ACCOUNT second approval
    u1, u2 = uuid4(), uuid4()
    v_prop = HoldView(
        id=uuid4(),
        scope=HoldScope.ACCOUNT,
        amount_paise=None,
        basis=HoldBasis.SUSPECTED_MULE_ACCOUNT,
        state=HoldState.PROPOSED,
        proposed_by=str(u1),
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
    with pytest.raises(SopViolationError):
        validate_first_approval(v_prop, approver_id=u1)
    assert validate_first_approval(v_prop, approver_id=u2) is HoldState.PENDING_SECOND_APPROVAL

    v_p2 = replace(v_prop, state=HoldState.PENDING_SECOND_APPROVAL, approved_by=u2)
    with pytest.raises(SopViolationError):
        validate_second_approval(
            v_p2, second_approver_id=uuid4(), roles=frozenset({Role.NODAL_OFFICER}), cfg=cfg
        )
    with pytest.raises(SopViolationError):
        validate_second_approval(
            v_p2, second_approver_id=u2, roles=frozenset({Role.COMPLIANCE_OFFICER}), cfg=cfg
        )
    assert (
        validate_second_approval(
            v_p2, second_approver_id=uuid4(), roles=frozenset({Role.COMPLIANCE_OFFICER}), cfg=cfg
        )
        is HoldState.ACTIVE_AWAITING_EXPLANATION
    )
    assert validate_rejection(v_p2) is HoldState.REJECTED_PROPOSAL
    assert (
        validate_decision(
            replace(v_p2, state=HoldState.UNDER_REVIEW),
            decision=HoldDecision.REMOVE,
        )
        is HoldState.RELEASED
    )
    assert (
        validate_lea_instruction(
            replace(v_p2, state=HoldState.UNDER_REVIEW),
            instruction=LeaInstructionType.RELEASE,
        )
        is HoldState.RELEASED
    )
    with pytest.raises(InvalidStateTransitionError):
        validate_decision(v_prop, decision=HoldDecision.REMOVE)

    # Extra branch coverage: closed account, account scope with amount_paise, invalid state transitions
    with pytest.raises(SopViolationError):
        compute_effective_amount_paise(
            HoldEligibilityInput(
                scope=HoldScope.AMOUNT,
                requested_amount_paise=200_000,
                account_balance_paise=500_000,
                account_type=AccountType.INDIVIDUAL,
                account_status=AccountStatus.CLOSED,
                justification=None,
                existing_active_account_hold=False,
            ),
            cfg,
        )
    with pytest.raises(SopViolationError):
        compute_effective_amount_paise(
            HoldEligibilityInput(
                scope=HoldScope.ACCOUNT,
                requested_amount_paise=200_000,
                account_balance_paise=500_000,
                account_type=AccountType.INDIVIDUAL,
                account_status=AccountStatus.ACTIVE,
                justification="x" * 90,
                existing_active_account_hold=False,
            ),
            cfg,
        )
    with pytest.raises(InvalidStateTransitionError):
        validate_first_approval(v_p2, approver_id=uuid4())
    with pytest.raises(InvalidStateTransitionError):
        validate_second_approval(
            v_prop, second_approver_id=uuid4(), roles=frozenset({Role.COMPLIANCE_OFFICER}), cfg=cfg
        )
    with pytest.raises(InvalidStateTransitionError):
        validate_rejection(replace(v_p2, state=HoldState.RELEASED))
    with pytest.raises(InvalidStateTransitionError):
        compute_explanation_intake(v_prop, received_at=datetime(2026, 12, 1, tzinfo=UTC), cfg=cfg)
    with pytest.raises(InvalidStateTransitionError):
        validate_lea_instruction(
            replace(v_p2, state=HoldState.RELEASED), instruction=LeaInstructionType.RELEASE
        )


def test_notices_multilingual_sop_fields_and_masking_and_retention() -> None:
    """T-SOP-16: Sandboxed Jinja notices in en/hi/bn carry officer contact & masked accounts."""
    renderer = NoticeRenderer()
    assert mask_account_number("998877661234") == "XXXX1234"
    assert mask_account_number("123") == "XXXX"

    t0 = datetime(2026, 12, 4, 10, 0, tzinfo=UTC)
    for lang in ("en", "hi", "bn"):
        r = render_hold_notice(
            renderer,
            params=HoldNoticeRenderInput(
                template_id="HOLD_PLACED_AMOUNT",
                language=lang,
                hold_ref="HOLD-001",
                account_number="998877664321",
                amount_paise=250_000,
                reasons=("PAYEE_PASS_THROUGH_FAST",),
                nodal_officer={"name": "A. Sen", "email": "nodal@prba.example", "phone": "1930"},
                explanation_due_at=t0 + timedelta(days=20),
            ),
        )
        assert "4321" in r.body
        assert "99887766" not in r.body
        assert "HOLD-001" in r.body
        assert "A. Sen" in r.body
        # hi/bn translations are NEEDS_NATIVE_REVIEW, so customers get the approved en source.
        assert r.review_status == "APPROVED"
        assert r.language == "en"
        if lang != "en":
            preview = renderer.render(
                template_id="HOLD_PLACED_AMOUNT",
                language=lang,
                context={
                    "hold_ref": "HOLD-001",
                    "account_masked": "XXXX4321",
                    "amount_inr": "₹2,500.00",
                    "amount_formatted": "₹2,500.00",
                    "reason": "PAYEE_PASS_THROUGH_FAST",
                    "reasons_text": "PAYEE_PASS_THROUGH_FAST",
                    "explanation_window_days": 20,
                    "explanation_due_ist": "2026-12-24 15:30 IST",
                    "nodal_officer_contact": "A. Sen",
                    "ncrp_ack_ref": "NCRP-SIM-1",
                    "ncrp_note": "NCRP-CFCFRMS (1930)",
                    "authority": "",
                    "reference_no": "",
                },
                allow_unreviewed=True,
            )
            assert preview.language == lang
            assert preview.review_status == "NEEDS_NATIVE_REVIEW"
            assert "XXXX4321" in preview.body

    cfg = default_sop_config()
    cfg_elapsed = cfg.model_copy(update={"day_counting": DayCounting.ELAPSED_24H})
    auto_e = compute_auto_release_at(
        reference_date=t0, max_expiry_at=t0 + timedelta(days=60), cfg=cfg_elapsed
    )
    assert auto_e == t0 + timedelta(days=30)
    assert (
        compute_next_deadline(
            HoldView(
                id=uuid4(),
                scope=HoldScope.AMOUNT,
                amount_paise=100_000,
                basis=HoldBasis.SUSPECTED_MULE_TRANSACTION,
                state=HoldState.RELEASED,
                proposed_by="u",
                approved_by=None,
                second_approved_by=None,
                placed_at=t0,
                notify_due_at=t0,
                notified_at=t0,
                explanation_due_at=t0,
                explanation_received_at=None,
                decision_due_at=t0,
                decided_at=t0,
                decision=HoldDecision.REMOVE,
                decision_notify_due_at=t0,
                decision_notified_at=t0,
                reference_date=None,
                auto_release_at=None,
                max_expiry_at=t0,
                lea_valid_until=None,
            )
        )
        is None
    )
    ret = compute_retention_until(placed_at=t0, account_closed_at=datetime(2026, 12, 4, tzinfo=UTC), cfg=cfg)
    assert ret.year == 2036


def test_hold_maker_checker_blocks_user_prefixed_actor_id() -> None:
    """Regression: `actor_from_principal` stores `user:<uuid>` in `proposed_by`."""
    proposer_id = uuid4()
    first_approver_id = uuid4()
    cfg = default_sop_config()
    proposed = HoldView(
        id=uuid4(),
        scope=HoldScope.ACCOUNT,
        amount_paise=None,
        basis=HoldBasis.SUSPECTED_MULE_TRANSACTION,
        state=HoldState.PROPOSED,
        proposed_by=f"user:{proposer_id}",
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
    with pytest.raises(SopViolationError):
        validate_first_approval(proposed, approver_id=proposer_id)

    pending_second = replace(
        proposed,
        state=HoldState.PENDING_SECOND_APPROVAL,
        approved_by=first_approver_id,
    )
    with pytest.raises(SopViolationError):
        validate_second_approval(
            pending_second,
            second_approver_id=proposer_id,
            roles=frozenset({Role.COMPLIANCE_OFFICER}),
            cfg=cfg,
        )


def test_breached_notice_deadlines_are_not_reselected() -> None:
    """A missed notice deadline is breached once, then the sweeper moves to the next real deadline."""
    t0 = datetime(2026, 12, 1, 5, 0, 0, tzinfo=UTC)
    base = HoldView(
        id=uuid4(),
        scope=HoldScope.AMOUNT,
        amount_paise=500_000,
        basis=HoldBasis.SUSPECTED_MULE_TRANSACTION,
        state=HoldState.UNDER_REVIEW,
        proposed_by="analyst",
        approved_by=uuid4(),
        second_approved_by=None,
        placed_at=t0,
        notify_due_at=t0 + timedelta(hours=1),
        notified_at=None,
        explanation_due_at=t0 + timedelta(days=7),
        explanation_received_at=None,
        decision_due_at=t0 + timedelta(days=15),
        decided_at=None,
        decision=None,
        decision_notify_due_at=t0 + timedelta(hours=2),
        decision_notified_at=None,
        reference_date=None,
        auto_release_at=None,
        max_expiry_at=t0 + timedelta(days=60),
        lea_valid_until=None,
    )
    assert compute_next_deadline(base) == (base.notify_due_at, HoldDeadlineKind.NOTICE_DUE)
    after_notice = replace(base, notice_breach_recorded=True)
    assert compute_next_deadline(after_notice) == (
        base.decision_notify_due_at,
        HoldDeadlineKind.DECISION_NOTICE_DUE,
    )
    after_both = replace(after_notice, decision_notice_breach_recorded=True)
    assert compute_next_deadline(after_both) == (base.decision_due_at, HoldDeadlineKind.DECISION_DUE)
    after_decision = replace(after_both, decision_breach_recorded=True)
    assert compute_next_deadline(after_decision) == (base.max_expiry_at, HoldDeadlineKind.MAX_EXPIRY)


def test_retention_from_a_leap_day_rolls_forward_and_never_shortens() -> None:
    """29 Feb has no anniversary in a non-leap year: retention lands on 1 Mar, never 28 Feb."""
    cfg = default_sop_config()
    leap = datetime(2028, 2, 29, 6, 0, tzinfo=UTC)  # 11:30 IST on 29 Feb 2028
    ret = compute_retention_until(placed_at=leap, account_closed_at=None, cfg=cfg)
    assert ret == date(2028 + cfg.retention.years_from_hold, 3, 1)
    # A closure on 29 Feb must not crash either.
    ret_closed = compute_retention_until(placed_at=leap, account_closed_at=leap, cfg=cfg)
    assert ret_closed >= ret
    # Hold activation on a leap day goes through the same path and must succeed.
    snap = compute_activation_deadlines(
        placed_at=leap, has_digital_contact=True, account_closed_at=None, cfg=cfg
    )
    assert snap.retention_until == ret
