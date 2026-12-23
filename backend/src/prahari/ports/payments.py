"""Ports and persistence records for real-time payment decisions, controls, policies, and models."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from prahari.core.pagination import Page
from prahari.domain.enums import ActorType, DecisionAction, PaymentRail, PaymentState, PolicyStatus


@dataclass(frozen=True, slots=True)
class PayerContext:
    """Authoritative payer account + customer risk posture loaded before scoring."""

    account_id: UUID
    customer_id: UUID
    customer_external_ref: str
    birth_year: int | None
    is_pwd: bool
    kill_switch_on: bool
    preferred_language: str
    has_effective_trusted_contact: bool
    active_trusted_contact_mobile_bidx: bytes | None = None


@dataclass(frozen=True, slots=True)
class PaymentDecisionRecord:
    """Full persisted decision row returned across repositories and services."""

    id: UUID
    tenant_id: UUID
    created_at: datetime
    txn_ref: str
    payer_account_id: UUID
    payer_customer_id: UUID
    payee_bidx: bytes
    payee_net_id: bytes | None
    amount_paise: int
    rail: PaymentRail
    action: DecisionAction
    obligations: tuple[str, ...]
    delay_seconds: int | None
    reason_codes: tuple[str, ...]
    payer_score: float
    payee_score: float | None
    payer_model: str
    payee_model: str | None
    policy_version: str
    policy_hash: str
    feature_schema_version: str
    feature_snapshot: dict[str, Any]
    degraded: bool
    server_latency_ms: float
    state: PaymentState
    state_changed_at: datetime
    release_at: datetime | None
    confirm_expires_at: datetime | None
    next_deadline_at: datetime | None
    version: int


@dataclass(frozen=True, slots=True)
class PaymentEventRecord:
    """Immutable payment state transition history row."""

    id: UUID
    tenant_id: UUID
    decision_id: UUID
    from_state: PaymentState | None
    to_state: PaymentState
    event: str
    actor_type: ActorType
    actor_id: str
    effective_at: datetime
    recorded_at: datetime
    details: dict[str, Any]


@dataclass(frozen=True, slots=True)
class CustomerNotice:
    """A rendered, encrypted customer notice to queue with a control change (R19 via outbox)."""

    template_id: str
    template_version: str
    template_sha256: str
    language: str
    body_enc: bytes
    due_at: datetime


@dataclass(frozen=True, slots=True)
class CreateDecisionCommand:
    """Atomic unit persisted into decisions, refs, first event, outbox, shadow_scores, and audit."""

    decision: PaymentDecisionRecord
    request_hash: bytes
    response_body: dict[str, Any]
    initial_event: PaymentEventRecord
    shadow_scores: tuple[tuple[UUID, float], ...]
    audit_actor_type: ActorType
    audit_actor_id: str
    request_id: str | None
    # Customer notice (e.g. PAYMENT_DELAYED) queued in the same transaction as the decision.
    customer_id: UUID | None = None
    customer_notice: CustomerNotice | None = None


@dataclass(frozen=True, slots=True)
class TransitionDecisionCommand:
    """Optimistic-locked state transition persisted alongside event, outbox, and audit."""

    tenant_id: UUID
    decision_id: UUID
    expected_version: int
    to_state: PaymentState
    state_changed_at: datetime
    release_at: datetime | None
    confirm_expires_at: datetime | None
    next_deadline_at: datetime | None
    event_record: PaymentEventRecord
    outbox_topic: str | None
    outbox_payload: dict[str, Any]
    request_id: str | None


@dataclass(frozen=True, slots=True)
class PolicyRecord:
    """Tenant policy lifecycle record."""

    tenant_id: UUID
    version: str
    content: dict[str, Any]
    content_hash: str
    status: PolicyStatus
    simulation: dict[str, Any] | None
    created_by: UUID
    approved_by: UUID | None
    created_at: datetime
    activated_at: datetime | None


class ActorContext:
    """Tenant and actor metadata attached to mutating commands."""

    __slots__ = ("actor_id", "actor_type", "request_id", "tenant_id")

    def __init__(
        self,
        *,
        tenant_id: UUID,
        actor_type: ActorType,
        actor_id: str,
        request_id: str | None = None,
    ) -> None:
        self.tenant_id = tenant_id
        self.actor_type = actor_type
        self.actor_id = actor_id
        self.request_id = request_id


@dataclass(frozen=True, slots=True)
class KillSwitchCmd:
    actor: ActorContext
    customer_id: UUID
    kill_switch_on: bool
    changed_at: datetime
    notice: CustomerNotice | None = None


@dataclass(frozen=True, slots=True)
class TrustedContactCmd:
    actor: ActorContext
    customer_id: UUID
    contact_name_enc: bytes
    contact_mobile_enc: bytes
    contact_mobile_bidx: bytes
    set_at: datetime
    effective_from: datetime
    notice: CustomerNotice | None = None


@dataclass(frozen=True, slots=True)
class RevokeTrustedContactCmd:
    actor: ActorContext
    customer_id: UUID
    revoked_at: datetime
    notice: CustomerNotice | None = None


@dataclass(frozen=True, slots=True)
class WhitelistPayeeCmd:
    actor: ActorContext
    payer_account_id: UUID
    payee_bidx: bytes
    whitelisted_at: datetime
    whitelist_effective_at: datetime


@dataclass(frozen=True, slots=True)
class ModelRecord:
    """Registered ML/heuristic scoring model entry."""

    id: UUID
    name: str
    version: str
    kind: str
    format: str
    artifact_uri: str | None
    artifact_sha256: str | None
    feature_schema_version: str
    metrics: dict[str, Any]
    status: str
    created_at: datetime
    promoted_at: datetime | None


class PaymentsRepository(Protocol):
    """Persistence port for Phase B6 scoring, state transitions, customer controls, policies, and models."""

    async def load_payer_context(
        self,
        *,
        tenant_id: UUID,
        account_bidx: bytes,
        customer_external_ref: str,
        now: datetime,
    ) -> PayerContext | None:
        """Load authoritative payer account & customer context for a tenant."""
        ...

    async def get_decision_ref(
        self,
        *,
        tenant_id: UUID,
        txn_ref: str,
    ) -> tuple[UUID, bytes, dict[str, Any]] | None:
        """Return `(decision_id, request_hash, response_body)` if `txn_ref` already exists."""
        ...

    async def save_decision_atomic(self, cmd: CreateDecisionCommand) -> tuple[bool, dict[str, Any]]:
        """Persist decision, idempotent ref, event, outbox, shadow_scores, and audit atomically."""
        ...

    async def get_decision(
        self,
        *,
        tenant_id: UUID,
        decision_id: UUID,
    ) -> PaymentDecisionRecord | None:
        """Fetch payment decision scoped strictly to `tenant_id` (404 cross-tenant)."""
        ...

    async def list_payment_events(
        self,
        *,
        tenant_id: UUID,
        decision_id: UUID,
    ) -> list[PaymentEventRecord]:
        """List chronological timeline events for a payment decision."""
        ...

    async def get_active_trusted_contact_bidx(
        self,
        *,
        tenant_id: UUID,
        customer_id: UUID,
        now: datetime,
    ) -> bytes | None:
        """Return currently effective trusted contact mobile blind index, or None."""
        ...

    async def list_decisions(
        self,
        *,
        tenant_id: UUID,
        state: PaymentState | None,
        limit: int,
        cursor: str | None,
    ) -> Page[PaymentDecisionRecord]:
        """Keyset-paginated listing of tenant payment decisions."""
        ...

    async def transition_decision(self, cmd: TransitionDecisionCommand) -> PaymentDecisionRecord:
        """Apply optimistic-locked state transition with event, outbox, and audit log."""
        ...

    async def find_customer_id_by_ref(self, *, tenant_id: UUID, external_ref: str) -> UUID | None:
        """Lookup customer UUID by external reference inside tenant scope."""
        ...

    async def get_customer_language(self, *, tenant_id: UUID, customer_id: UUID) -> str:
        """Customer's preferred notice language (`en` when unknown)."""
        ...

    async def set_kill_switch(self, cmd: KillSwitchCmd) -> None:
        """Toggle customer digital payment kill switch with audit record."""
        ...

    async def upsert_trusted_contact(self, cmd: TrustedContactCmd) -> UUID:
        """Replace active trusted contact with cooling period `effective_from`."""
        ...

    async def revoke_trusted_contact(self, cmd: RevokeTrustedContactCmd) -> bool:
        """Revoke currently active trusted contact."""
        ...

    async def whitelist_payee(self, cmd: WhitelistPayeeCmd) -> None:
        """Mark beneficiary payee as whitelisted after cooling period."""
        ...

    async def list_policies(self, *, tenant_id: UUID) -> list[PolicyRecord]:
        """List all policies for tenant."""
        ...

    async def get_active_and_shadow_policies(
        self,
        *,
        tenant_id: UUID,
    ) -> tuple[PolicyRecord | None, PolicyRecord | None]:
        """Return `(active_policy, shadow_policy)` for tenant."""
        ...

    async def get_policy(self, *, tenant_id: UUID, version: str) -> PolicyRecord | None:
        """Fetch specific policy version for tenant."""
        ...

    async def upsert_policy(self, record: PolicyRecord, *, actor: ActorContext, at: datetime) -> PolicyRecord:
        """Create or update a DRAFT policy version, auditing it in the same transaction (R20)."""
        ...

    async def update_policy(
        self,
        record: PolicyRecord,
        *,
        actor: ActorContext,
        action: str,
        at: datetime,
        expected: PolicyRecord | None = None,
    ) -> PolicyRecord:
        """Persist a policy lifecycle change and its audit entry `action` atomically (R20).

        When `expected` is given the write is a compare-and-set: it applies only if the stored
        status and approver still match `expected`, otherwise it raises `ConflictError`, so two
        concurrent lifecycle actions cannot both succeed from the same read.
        """
        ...

    async def list_recent_decision_snapshots(
        self,
        *,
        tenant_id: UUID,
        limit: int = 200,
    ) -> list[PaymentDecisionRecord]:
        """Return recent payment decisions for offline policy replay simulation."""
        ...

    async def list_models(self) -> list[ModelRecord]:
        """List registered models across registry."""
        ...

    async def create_model(self, model: ModelRecord, *, actor: ActorContext) -> ModelRecord:
        """Register a new scoring model version, audited in the same transaction (R20)."""
        ...

    async def get_model(self, model_id: UUID) -> ModelRecord | None:
        """Fetch model by ID."""
        ...

    async def promote_model(
        self, *, model_id: UUID, promoted_at: datetime, actor: ActorContext
    ) -> ModelRecord:
        """Promote model to CHAMPION, retiring prior CHAMPION of the same kind."""
        ...
