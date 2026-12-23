"""Unit tests for Phase B6 scoring, Policy DSL (T-PAY-11), state machine (T-PAY-09), and audit chain."""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from prahari.adapters.models.yaml_loader import (
    load_baseline_mule_model,
    load_baseline_payer_model,
    load_default_compiled_policy,
)
from prahari.core.errors import InvalidStateTransitionError, PolicyInvalidError
from prahari.domain.audit import (
    GENESIS_PREV_HASH,
    AuditBody,
    AuditChainRow,
    compute_audit_hash,
    verify_audit_chain,
)
from prahari.domain.enums import DecisionAction, PaymentState
from prahari.domain.features import FeatureSchemaFs1, MuleFeatureVector, Welford
from prahari.domain.payments import (
    InitialScheduleInput,
    PaymentEvent,
    PaymentTransitionInput,
    apply_payment_transition,
    initial_payment_state,
)
from prahari.domain.policy import compile_policy, evaluate_policy
from prahari.domain.scoring import SessionSignals, fuse_payee_risk


def test_baseline_payer_and_mule_model_numbers_pinned() -> None:
    """Verify S9.6 pinned z-score example: intercept -3.2 + 1.6 + 1.4 + 0.9 + 1.1 = 1.8 -> 0.8581."""
    payer_model = load_baseline_payer_model()
    w = Welford()
    for val in (10_000, 12_000, 14_000, 16_000, 18_000):
        w = w.push(math.log1p(val / 100.0))

    res = payer_model.score(
        features=FeatureSchemaFs1(
            first_time_payee=True,
            liquidity_event_72h=True,
            payer_amount_stats_n=w.n,
            payer_amount_mean_log=w.mean,
            payer_amount_m2_log=w.m2,
        ),
        amount_paise=5_000_000,
        customer_age_years=40,
        hour_ist=14,
        session=SessionSignals(on_active_call=True),
    )
    assert math.isclose(res.score, 1.0 / (1.0 + math.exp(-1.8)), rel_tol=1e-6)
    assert res.top_reasons[0] == "ON_ACTIVE_CALL"
    assert set(res.top_reasons) == {
        "ON_ACTIVE_CALL",
        "LIQUIDITY_EVENT_72H",
        "AMOUNT_SPIKE",
        "FIRST_TIME_PAYEE",
    }

    mule_model = load_baseline_mule_model()
    m_res = mule_model.score(
        MuleFeatureVector(
            account_age_days=10,
            credits_24h_count=8,
            credits_24h_paise=5_000_000,
            distinct_payers_24h=7,
            distinct_payer_banks_24h=4,
            pass_through_ratio_1h=0.92,
            median_dwell_minutes=12.0,
            credits_30d_paise=10_000_000,
            declared_ratio_30d=6.5,
            dormant_reactivated=False,
            new_device_before_burst=True,
        )
    )
    assert m_res.score > 0.90
    assert "PAYEE_PASS_THROUGH_FAST" in m_res.top_reasons


def test_payee_risk_fusion_s9_8() -> None:
    """Cleared consortium overrides stale external suspicion when local mule score exists."""
    cleared_override = fuse_payee_risk(local=0.12, consortium="CLEARED", mobile=None, revoked=False)
    assert cleared_override.basis == "local"
    assert cleared_override.score == pytest.approx(0.12)

    revoked_hit = fuse_payee_risk(local=0.1, consortium="WATCH", mobile="MEDIUM", revoked=True)
    assert revoked_hit.basis == "revoked"
    assert revoked_hit.score == pytest.approx(0.95)
    assert "PAYEE_CONSORTIUM_CONFIRMED" in revoked_hit.reasons

    no_signal = fuse_payee_risk(local=None, consortium=None, mobile=None, revoked=False)
    assert no_signal.score == 0.0
    assert no_signal.basis == "NO_SIGNAL"


def test_t_pay_11_policy_validation_precedence_and_null_safety() -> None:
    """T-PAY-11: Unknown facts & unresolved $thresholds fail; precedence & obligations compose cleanly."""
    with pytest.raises(PolicyInvalidError, match="Unknown policy fact"):
        compile_policy(
            {
                "policy_version": "bad-1",
                "rules": [
                    {
                        "id": "R1",
                        "when": {"fact": "nonexistent.fact", "op": "eq", "value": 1},
                        "then": {"action": "DECLINE"},
                    }
                ],
            }
        )

    with pytest.raises(PolicyInvalidError, match="Unresolved threshold"):
        compile_policy(
            {
                "policy_version": "bad-2",
                "rules": [
                    {
                        "id": "R1",
                        "when": {"fact": "txn.amount_paise", "op": "gt", "value": "$missing_var"},
                        "then": {"action": "ALLOW"},
                    }
                ],
            }
        )

    _, compiled = load_default_compiled_policy()
    facts = {
        "txn.amount_paise": 6_000_000,
        "txn.rail": "UPI",
        "txn.is_app_transfer": True,
        "txn.hour_ist": 12,
        "txn.channel": "MOBILE_APP",
        "customer.age_years": None,  # null age safely fails >= 70
        "customer.is_pwd": False,
        "customer.kill_switch_on": False,
        "customer.has_effective_trusted_contact": False,
        "payer.score": 0.65,
        "payee.score": 0.20,
        "payee.consortium_level": None,
        "payee.revoked_mobile": False,
        "payee.account_type_class": "INDIVIDUAL",
        "payee.whitelisted_effective": False,
        "system.degraded": False,
    }
    res = evaluate_policy(compiled, facts, model_top_reasons=("ON_ACTIVE_CALL",))
    assert res.action is DecisionAction.DELAY
    assert res.obligations == ("DELAY", "WARN")
    assert "RBI_APP_LAG" in res.reasons
    assert "ON_ACTIVE_CALL" in res.reasons


def test_t_pay_09_invalid_transitions_and_deadlines() -> None:
    """T-PAY-09: Exhaustively enforce guards and invalid state transitions -> 409."""
    now = datetime(2026, 12, 4, 10, 0, tzinfo=UTC)
    sched = initial_payment_state(
        InitialScheduleInput(
            action=DecisionAction.DELAY,
            obligations=("DELAY",),
            decided_at=now,
            delay_seconds=3600,
            confirm_ttl_seconds=1800,
        )
    )
    assert sched.state is PaymentState.DELAYED
    assert sched.release_at == now + timedelta(hours=1)

    with pytest.raises(InvalidStateTransitionError):
        apply_payment_transition(
            PaymentTransitionInput(
                current_state=PaymentState.DELAYED,
                event=PaymentEvent.DEADLINE_RELEASE,
                now=now + timedelta(minutes=30),
                release_at=sched.release_at,
                confirm_expires_at=None,
                has_delay_obligation=True,
            )
        )

    released = apply_payment_transition(
        PaymentTransitionInput(
            current_state=PaymentState.DELAYED,
            event=PaymentEvent.DEADLINE_RELEASE,
            now=now + timedelta(hours=1),
            release_at=sched.release_at,
            confirm_expires_at=None,
            has_delay_obligation=True,
        )
    )
    assert released.to_state is PaymentState.APPROVED

    executed = apply_payment_transition(
        PaymentTransitionInput(
            current_state=PaymentState.APPROVED,
            event=PaymentEvent.OUTCOME_EXECUTED,
            now=now + timedelta(hours=1, minutes=1),
            release_at=None,
            confirm_expires_at=None,
            has_delay_obligation=False,
        )
    )
    assert executed.to_state is PaymentState.EXECUTED

    for event in PaymentEvent:
        with pytest.raises(InvalidStateTransitionError):
            apply_payment_transition(
                PaymentTransitionInput(
                    current_state=PaymentState.EXECUTED,
                    event=event,
                    now=now + timedelta(hours=2),
                    release_at=None,
                    confirm_expires_at=None,
                    has_delay_obligation=False,
                )
            )


def test_audit_hash_chain_detects_tampering() -> None:
    """Verify S9.13 SHA-256 hash chain passes valid logs and catches mutated row payload."""
    tid = uuid4()
    t0 = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
    b1 = AuditBody(
        tenant_id=tid,
        seq=1,
        occurred_at=t0,
        actor_type="API_CLIENT",
        actor_id="c1",
        action="payment.scored",
        entity_type="PAYMENT_DECISION",
        entity_id="d1",
        request_id="r1",
        payload={"action": "ALLOW"},
    )
    h1 = compute_audit_hash(GENESIS_PREV_HASH, b1)
    b2 = AuditBody(
        tenant_id=tid,
        seq=2,
        occurred_at=t0 + timedelta(seconds=1),
        actor_type="USER",
        actor_id="u1",
        action="payment.outcome_executed",
        entity_type="PAYMENT_DECISION",
        entity_id="d1",
        request_id="r2",
        payload={"outcome": "EXECUTED"},
    )
    h2 = compute_audit_hash(h1, b2)

    row1 = AuditChainRow(
        1,
        b1.occurred_at,
        tid,
        "API_CLIENT",
        "c1",
        "payment.scored",
        "PAYMENT_DECISION",
        "d1",
        "r1",
        b1.payload,
        GENESIS_PREV_HASH,
        h1,
    )
    row2 = AuditChainRow(
        2,
        b2.occurred_at,
        tid,
        "USER",
        "u1",
        "payment.outcome_executed",
        "PAYMENT_DECISION",
        "d1",
        "r2",
        b2.payload,
        h1,
        h2,
    )

    ok_res = verify_audit_chain([row1, row2])
    assert ok_res.ok is True
    assert ok_res.checked_count == 2

    tampered = AuditChainRow(
        1,
        b1.occurred_at,
        tid,
        "API_CLIENT",
        "c1",
        "payment.scored",
        "PAYMENT_DECISION",
        "d1",
        "r1",
        {"action": "DECLINE"},
        GENESIS_PREV_HASH,
        h1,
    )
    bad_res = verify_audit_chain([tampered, row2])
    assert bad_res.ok is False
    assert bad_res.broken_at_seq == 1


def test_policy_all_operators_and_validation_errors() -> None:
    """Cover every Policy DSL operator, combinator, and validation error branch."""
    compiled = compile_policy(
        {
            "policy_version": "ops-1",
            "thresholds": {"lo": 100, "hi": 500},
            "rules": [
                {
                    "id": "R_OPS",
                    "when": {
                        "all": [
                            {"fact": "txn.amount_paise", "op": "between", "value": ["$lo", "$hi"]},
                            {"fact": "txn.amount_paise", "op": "gt", "value": 99},
                            {"fact": "txn.amount_paise", "op": "lte", "value": 500},
                            {"fact": "txn.amount_paise", "op": "lt", "value": 501},
                            {"fact": "txn.rail", "op": "ne", "value": "RTGS"},
                            {"fact": "txn.rail", "op": "not_in", "value": ["NEFT", "RTGS"]},
                            {"fact": "payee.consortium_level", "op": "is_null"},
                            {"fact": "payee.score", "op": "is_not_null"},
                            {"not": {"fact": "customer.kill_switch_on", "op": "eq", "value": True}},
                        ]
                    },
                    "then": {"obligation": "WARN", "reasons": ["FIRST_TIME_PAYEE"]},
                }
            ],
            "degraded": {"allow_below_paise": "$hi", "else_action": "HOLD_FOR_REVIEW"},
        }
    )
    res = evaluate_policy(
        compiled,
        {
            "txn.amount_paise": 250,
            "txn.rail": "UPI",
            "payee.consortium_level": None,
            "payee.score": 0.1,
            "customer.kill_switch_on": False,
        },
    )
    assert res.action is DecisionAction.WARN

    bad_docs: list[dict[str, object]] = [
        {"policy_version": "", "rules": []},
        {"policy_version": "1", "thresholds": {"bad": True}, "rules": []},
        {"policy_version": "1", "rules": []},
        {"policy_version": "1", "rules": [{"id": "", "when": {}, "then": {}}]},
        {"policy_version": "1", "rules": [{"id": "R1", "when": {"all": []}, "then": {}}]},
        {"policy_version": "1", "rules": [{"id": "R1", "when": {"any": []}, "then": {}}]},
        {
            "policy_version": "1",
            "rules": [
                {
                    "id": "R1",
                    "when": {"fact": "txn.rail", "op": "bad_op", "value": "x"},
                    "then": {"action": "ALLOW"},
                }
            ],
        },
        {
            "policy_version": "1",
            "rules": [
                {
                    "id": "R1",
                    "when": {"fact": "txn.amount_paise", "op": "between", "value": [1]},
                    "then": {"action": "ALLOW"},
                }
            ],
        },
        {
            "policy_version": "1",
            "rules": [
                {
                    "id": "R1",
                    "when": {"fact": "txn.rail", "op": "in", "value": "not-list"},
                    "then": {"action": "ALLOW"},
                }
            ],
        },
        {
            "policy_version": "1",
            "rules": [
                {
                    "id": "R1",
                    "when": {"fact": "txn.rail", "op": "eq", "value": "UPI"},
                    "then": {"action": "BAD_ACT"},
                }
            ],
        },
        {
            "policy_version": "1",
            "rules": [
                {
                    "id": "R1",
                    "when": {"fact": "txn.rail", "op": "eq", "value": "UPI"},
                    "then": {"obligation": "BAD_OBL"},
                }
            ],
        },
    ]
    for bad in bad_docs:
        with pytest.raises(PolicyInvalidError):
            compile_policy(bad)


def test_payment_state_machine_full_branches() -> None:
    """Cover trusted reject/expire, delayed expiry, under-review decline, and outcome failed."""
    now = datetime(2026, 12, 4, 10, 0, tzinfo=UTC)

    # DECLINED initial
    s_decl = initial_payment_state(InitialScheduleInput(DecisionAction.DECLINE, (), now, None, 1800))
    assert s_decl.state is PaymentState.DECLINED

    # UNDER_REVIEW -> ANALYST_DECLINE -> DECLINED
    s_rev = initial_payment_state(InitialScheduleInput(DecisionAction.HOLD_FOR_REVIEW, (), now, None, 1800))
    assert s_rev.state is PaymentState.UNDER_REVIEW
    res_decl = apply_payment_transition(
        PaymentTransitionInput(
            PaymentState.UNDER_REVIEW, PaymentEvent.ANALYST_DECLINE, now, None, None, False
        )
    )
    assert res_decl.to_state is PaymentState.DECLINED

    # AWAITING_TRUSTED_CONFIRMATION without delay -> TRUSTED_CONFIRM -> APPROVED -> OUTCOME_FAILED -> FAILED
    s_tc = initial_payment_state(
        InitialScheduleInput(DecisionAction.TRUSTED_CONFIRM, ("TRUSTED_CONFIRM",), now, None, 1800)
    )
    assert s_tc.state is PaymentState.AWAITING_TRUSTED_CONFIRMATION
    res_tc = apply_payment_transition(
        PaymentTransitionInput(
            PaymentState.AWAITING_TRUSTED_CONFIRMATION,
            PaymentEvent.TRUSTED_CONFIRM,
            now + timedelta(seconds=60),
            None,
            s_tc.confirm_expires_at,
            False,
        )
    )
    assert res_tc.to_state is PaymentState.APPROVED
    res_fail = apply_payment_transition(
        PaymentTransitionInput(PaymentState.APPROVED, PaymentEvent.OUTCOME_FAILED, now, None, None, False)
    )
    assert res_fail.to_state is PaymentState.FAILED

    # TRUSTED_REJECT and DEADLINE_EXPIRE
    res_rej = apply_payment_transition(
        PaymentTransitionInput(
            PaymentState.AWAITING_TRUSTED_CONFIRMATION,
            PaymentEvent.TRUSTED_REJECT,
            now + timedelta(seconds=60),
            None,
            s_tc.confirm_expires_at,
            False,
        )
    )
    assert res_rej.to_state is PaymentState.DECLINED

    with pytest.raises(InvalidStateTransitionError):
        apply_payment_transition(
            PaymentTransitionInput(
                PaymentState.AWAITING_TRUSTED_CONFIRMATION,
                PaymentEvent.TRUSTED_CONFIRM,
                now + timedelta(seconds=1900),
                None,
                s_tc.confirm_expires_at,
                False,
            )
        )
    res_exp = apply_payment_transition(
        PaymentTransitionInput(
            PaymentState.AWAITING_TRUSTED_CONFIRMATION,
            PaymentEvent.DEADLINE_EXPIRE,
            now + timedelta(seconds=1900),
            None,
            s_tc.confirm_expires_at,
            False,
        )
    )
    assert res_exp.to_state is PaymentState.EXPIRED

    # Late cancel rejected
    with pytest.raises(InvalidStateTransitionError):
        apply_payment_transition(
            PaymentTransitionInput(
                PaymentState.DELAYED,
                PaymentEvent.CUSTOMER_CANCEL,
                now + timedelta(hours=2),
                now + timedelta(hours=1),
                None,
                True,
            )
        )


def test_under_review_expires_fail_closed_after_review_sla() -> None:
    """P0: an unreviewed payment is never auto-approved; past the review SLA it expires."""
    decided = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    due = decided + timedelta(hours=2)
    with pytest.raises(InvalidStateTransitionError):
        apply_payment_transition(
            PaymentTransitionInput(
                current_state=PaymentState.UNDER_REVIEW,
                event=PaymentEvent.DEADLINE_EXPIRE,
                now=due - timedelta(seconds=1),
                release_at=None,
                confirm_expires_at=None,
                has_delay_obligation=False,
                review_due_at=due,
            )
        )
    with pytest.raises(InvalidStateTransitionError):
        apply_payment_transition(
            PaymentTransitionInput(
                current_state=PaymentState.UNDER_REVIEW,
                event=PaymentEvent.DEADLINE_EXPIRE,
                now=due,
                release_at=None,
                confirm_expires_at=None,
                has_delay_obligation=False,
                review_due_at=None,
            )
        )
    res = apply_payment_transition(
        PaymentTransitionInput(
            current_state=PaymentState.UNDER_REVIEW,
            event=PaymentEvent.DEADLINE_EXPIRE,
            now=due,
            release_at=None,
            confirm_expires_at=None,
            has_delay_obligation=False,
            review_due_at=due,
        )
    )
    assert res.to_state is PaymentState.EXPIRED
    assert res.next_deadline_at is None
