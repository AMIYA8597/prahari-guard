"""Policy lifecycle state guards (shadow, approve, activate)."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from prahari.application.payments.admin_service import PolicyAdminService
from prahari.core.clock import FrozenClock
from prahari.core.errors import ConflictError, ForbiddenError, InvalidStateTransitionError
from prahari.domain.enums import ActorType, PolicyStatus
from prahari.domain.policy import canonical_policy_hash
from prahari.ports.payments import ActorContext, PolicyRecord
from tests.factories.payments_fakes import InMemoryPaymentsRepository

NOW = datetime(2026, 12, 13, 6, 0, tzinfo=UTC)
_POLICY: dict[str, object] = {
    "policy_version": "2026.12.g",
    "thresholds": {},
    "rules": [
        {
            "id": "R1",
            "when": {"fact": "txn.amount_paise", "op": "gte", "value": 100},
            "then": {"action": "WARN", "reasons": ["NEW_PAYEE"]},
        }
    ],
    "degraded": {"allow_below_paise": 1000, "else_action": "HOLD_FOR_REVIEW"},
}


def _setup(status: PolicyStatus, approved_by: UUID | None = None) -> tuple[PolicyAdminService, UUID, UUID]:
    tid, creator = uuid4(), uuid4()
    repo = InMemoryPaymentsRepository()
    repo.policies[(tid, "2026.12.g")] = PolicyRecord(
        tenant_id=tid,
        version="2026.12.g",
        content=_POLICY,
        content_hash=canonical_policy_hash(_POLICY),
        status=status,
        simulation={"changed_count": 0},
        created_by=creator,
        approved_by=approved_by,
        created_at=NOW,
        activated_at=None,
    )
    return PolicyAdminService(repo=repo, clock=FrozenClock(NOW)), tid, creator


ACTOR = ActorContext(tenant_id=uuid4(), actor_type=ActorType.USER, actor_id="u-admin", request_id="r1")


@pytest.mark.parametrize(
    "status", [PolicyStatus.DRAFT, PolicyStatus.ACTIVE, PolicyStatus.RETIRED, PolicyStatus.SHADOW]
)
async def test_only_simulated_policies_can_be_shadowed(status: PolicyStatus) -> None:
    svc, tid, _ = _setup(status)
    with pytest.raises(InvalidStateTransitionError):
        await svc.shadow_policy(tenant_id=tid, version="2026.12.g", actor=ACTOR)


async def test_shadowed_policy_can_still_be_approved_and_activated() -> None:
    svc, tid, _ = _setup(PolicyStatus.PENDING_APPROVAL)
    shadowed = await svc.shadow_policy(tenant_id=tid, version="2026.12.g", actor=ACTOR)
    assert shadowed.status is PolicyStatus.SHADOW
    approver = uuid4()
    approved = await svc.approve_policy(tenant_id=tid, version="2026.12.g", approver_id=approver, actor=ACTOR)
    assert approved.approved_by == approver
    active = await svc.activate_policy(tenant_id=tid, version="2026.12.g", activator_id=uuid4(), actor=ACTOR)
    assert active.status is PolicyStatus.ACTIVE


async def test_approval_cannot_be_overwritten_and_active_cannot_be_reactivated() -> None:
    svc, tid, _ = _setup(PolicyStatus.PENDING_APPROVAL, approved_by=uuid4())
    with pytest.raises(InvalidStateTransitionError, match="already approved"):
        await svc.approve_policy(tenant_id=tid, version="2026.12.g", approver_id=uuid4(), actor=ACTOR)
    svc2, tid2, _ = _setup(PolicyStatus.ACTIVE, approved_by=uuid4())
    with pytest.raises(InvalidStateTransitionError, match="already active"):
        await svc2.activate_policy(tenant_id=tid2, version="2026.12.g", activator_id=uuid4(), actor=ACTOR)


async def test_creator_cannot_activate_their_own_policy() -> None:
    svc, tid, creator = _setup(PolicyStatus.PENDING_APPROVAL, approved_by=uuid4())
    with pytest.raises(ForbiddenError, match="creator cannot activate"):
        await svc.activate_policy(tenant_id=tid, version="2026.12.g", activator_id=creator, actor=ACTOR)


async def test_concurrent_approval_from_a_stale_read_conflicts() -> None:
    """Two approvers read the same unapproved policy; only the first write may succeed."""
    svc, tid, _ = _setup(PolicyStatus.PENDING_APPROVAL)
    repo = svc.repo
    stale = await repo.get_policy(tenant_id=tid, version="2026.12.g")
    assert stale is not None

    async def stale_get(**_: object) -> PolicyRecord | None:
        return stale

    await svc.approve_policy(tenant_id=tid, version="2026.12.g", approver_id=uuid4(), actor=ACTOR)
    repo.get_policy = stale_get  # type: ignore[method-assign]  # replay the pre-approval read
    with pytest.raises(ConflictError, match="changed concurrently"):
        await svc.approve_policy(tenant_id=tid, version="2026.12.g", approver_id=uuid4(), actor=ACTOR)
