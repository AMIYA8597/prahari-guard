"""Policy simulation replays the stored decision facts, never assumed ones (P4 item 27, R1)."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from prahari.application.payments.admin_service import PolicyAdminService
from prahari.core.clock import FrozenClock
from prahari.core.errors import PolicyInvalidError
from prahari.core.ids import new_id
from prahari.domain.enums import ActorType, DecisionAction, PaymentRail, PaymentState, PolicyStatus
from prahari.domain.policy import _compile_condition, canonical_policy_hash
from prahari.ports.payments import ActorContext, PaymentDecisionRecord, PolicyRecord
from tests.factories.payments_fakes import InMemoryPaymentsRepository

NOW = datetime(2026, 12, 5, 10, 0, tzinfo=UTC)

# Declines only payments initiated while the payer is on an active call.
_POLICY = {
    "policy_version": "2026.12.sim",
    "thresholds": {},
    "rules": [
        {
            "id": "CALL",
            "when": {"fact": "payer.on_active_call", "op": "eq", "value": True},
            "then": {"action": "DECLINE", "reasons": ["ON_ACTIVE_CALL"]},
        }
    ],
    "degraded": {"allow_below_paise": 1000000, "else_action": "HOLD_FOR_REVIEW"},
}


def _decision(tenant_id: object, snapshot: dict[str, object]) -> PaymentDecisionRecord:
    return PaymentDecisionRecord(
        id=new_id(),
        tenant_id=tenant_id,  # type: ignore[arg-type]  # UUID from uuid4()
        created_at=NOW,
        txn_ref=f"SIM-{new_id().hex[:6]}",
        payer_account_id=uuid4(),
        payer_customer_id=uuid4(),
        payee_bidx=b"\x01" * 32,
        payee_net_id=None,
        amount_paise=500_000,
        rail=PaymentRail.UPI,
        action=DecisionAction.ALLOW,
        obligations=(),
        delay_seconds=None,
        reason_codes=(),
        payer_score=0.1,
        payee_score=0.0,
        payer_model="baseline_payer@1.0.0",
        payee_model="fusion_v1",
        policy_version="2026.12.0",
        policy_hash="h",
        feature_schema_version="fs-1",
        feature_snapshot=snapshot,
        degraded=False,
        server_latency_ms=1.0,
        state=PaymentState.EXECUTED,
        state_changed_at=NOW,
        release_at=None,
        confirm_expires_at=None,
        next_deadline_at=None,
        version=1,
    )


async def test_simulation_uses_stored_facts_and_counts_unreplayable_decisions() -> None:
    tid = uuid4()
    repo = InMemoryPaymentsRepository()
    repo.policies[(tid, "2026.12.sim")] = PolicyRecord(
        tenant_id=tid,
        version="2026.12.sim",
        content=_POLICY,
        content_hash=canonical_policy_hash(_POLICY),
        status=PolicyStatus.DRAFT,
        simulation=None,
        created_by=uuid4(),
        approved_by=None,
        created_at=NOW,
        activated_at=None,
    )
    on_call = _decision(tid, {"policy_facts": {"payer.on_active_call": True}, "model_top_reasons": []})
    calm = _decision(tid, {"policy_facts": {"payer.on_active_call": False}, "model_top_reasons": []})
    legacy = _decision(tid, {"out_count_1h": 0})  # recorded before facts were persisted
    for d in (on_call, calm, legacy, replace(calm, id=new_id())):
        repo.decisions[(tid, d.id)] = d

    svc = PolicyAdminService(repo=repo, clock=FrozenClock(NOW))
    actor = ActorContext(tenant_id=tid, actor_type=ActorType.USER, actor_id="u-admin", request_id="r1")
    pol = await svc.simulate_policy(tenant_id=tid, version="2026.12.sim", actor=actor)
    assert pol.simulation == {
        "sampled_count": 4,
        "evaluated_count": 3,
        "skipped_without_facts": 1,
        "changed_count": 1,
        "action_deltas": {"ALLOW->DECLINE": 1},
    }
    assert pol.status is PolicyStatus.PENDING_APPROVAL
    # R20: the lifecycle change is audited with the acting principal and the action time.
    assert repo.lifecycle_audit == [("policy.simulated", "POLICY", "2026.12.sim", "u-admin", NOW)]


@pytest.mark.parametrize(
    ("cond", "why"),
    [
        ({"fact": "txn.rail", "op": "gt", "value": 5}, "numeric fact"),
        ({"fact": "txn.amount_paise", "op": "gte", "value": "lots"}, "does not match"),
        ({"fact": "payee.revoked_mobile", "op": "eq", "value": 1}, "does not match"),
        ({"fact": "txn.rail", "op": "in", "value": ["UPI", 3]}, "does not match"),
        ({"fact": "payer.score", "op": "between", "value": [0.1, "x"]}, "does not match"),
    ],
)
def test_policy_rejects_values_that_cannot_compare_with_the_fact(cond: dict[str, object], why: str) -> None:
    """A badly typed rule fails at compile/approval time, not on every scoring call."""
    with pytest.raises(PolicyInvalidError, match=why):
        _compile_condition(cond, {})


def test_policy_accepts_well_typed_values_including_null_checks() -> None:
    for cond in (
        {"fact": "payer.score", "op": "gte", "value": 1},
        {"fact": "payee.consortium_level", "op": "eq", "value": None},
        {"fact": "payee.consortium_level", "op": "in", "value": ["CONFIRMED", "HIGH"]},
        {"fact": "customer.age_years", "op": "is_null"},
    ):
        _compile_condition(cond, {})
