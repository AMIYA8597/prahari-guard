"""Customer protection controls, Policy DSL maker-checker lifecycle, and model registry services."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from prahari.application.payments.scoring_service import resolve_payee_bidx_for_whitelist
from prahari.core.clock import Clock
from prahari.core.crypto import AesGcmKeyring, BlindIndexer, KeyProvider
from prahari.core.errors import ConflictError, ForbiddenError, InvalidStateTransitionError, NotFoundError
from prahari.core.ids import new_id
from prahari.core.timeutil import IST, ensure_utc
from prahari.domain.enums import (
    IdentifierType,
    ModelFormat,
    ModelKind,
    ModelStatus,
    PolicyStatus,
)
from prahari.domain.policy import canonical_policy_hash, compile_policy, evaluate_policy
from prahari.ports.notices import NoticeRendererPort
from prahari.ports.payments import (
    ActorContext,
    CustomerNotice,
    KillSwitchCmd,
    ModelRecord,
    PaymentsRepository,
    PolicyRecord,
    RevokeTrustedContactCmd,
    TrustedContactCmd,
    WhitelistPayeeCmd,
)
from prahari.settings import Settings

_COOLING_PERIOD = timedelta(hours=24)


_REGISTRABLE_MODEL_STATUSES = frozenset({ModelStatus.REGISTERED, ModelStatus.SHADOW})


@dataclass(frozen=True, slots=True)
class ModelRegistrationInput:
    """Parameters for registering a new model in the registry."""

    name: str
    version: str
    kind: ModelKind
    fmt: ModelFormat
    artifact_uri: str | None
    artifact_sha256: str | None
    feature_schema_version: str
    metrics: dict[str, Any]
    status: ModelStatus


class CustomerControlsService:
    """Customer kill switch, 24h-cooled trusted contact, and payee whitelisting."""

    def __init__(
        self,
        *,
        repo: PaymentsRepository,
        settings: Settings,
        clock: Clock,
        key_provider: KeyProvider | None = None,
        notice_renderer: NoticeRendererPort | None = None,
    ) -> None:
        self.repo = repo
        self.settings = settings
        self.clock = clock
        self._key_provider = key_provider
        self._notice_renderer = notice_renderer

    def _keyring(self) -> AesGcmKeyring:
        if self._key_provider is not None:
            return self._key_provider.get_pii_keyring()
        return AesGcmKeyring(self.settings.pii_keys, self.settings.PII_ACTIVE_KID)

    async def _control_notice(
        self,
        *,
        tenant_id: UUID,
        customer_id: UUID,
        template_id: str,
        status_label: str,
        effective_at: datetime,
    ) -> CustomerNotice | None:
        """Render and encrypt the customer notice for a self-service control change.

        Customers are told whenever their own payment controls change (a silent change is an
        account-takeover signal). Delivery happens later in the `notice.deliver` job (R19).
        """
        if self._notice_renderer is None:
            return None
        language = await self.repo.get_customer_language(tenant_id=tenant_id, customer_id=customer_id)
        rendered = self._notice_renderer.render(
            template_id=template_id,
            language=language,
            channel="IN_APP",
            context={
                "status_label": status_label,
                "effective_at_ist": ensure_utc(effective_at).astimezone(IST).strftime("%d %b %Y, %I:%M %p"),
            },
        )
        return CustomerNotice(
            template_id=rendered.template_id,
            template_version=rendered.template_version,
            template_sha256=rendered.template_sha256,
            language=rendered.language,
            body_enc=self._keyring().encrypt(rendered.body, aad=str(tenant_id).encode("utf-8")),
            due_at=self.clock.now(),
        )

    async def set_kill_switch(
        self,
        *,
        actor: ActorContext,
        customer_ref: str,
        kill_switch_on: bool,
    ) -> dict[str, Any]:
        cust_id = await self.repo.find_customer_id_by_ref(
            tenant_id=actor.tenant_id, external_ref=customer_ref
        )
        if cust_id is None:
            msg = f"Customer {customer_ref!r} not found"
            raise NotFoundError(msg)
        now = self.clock.now()
        notice = await self._control_notice(
            tenant_id=actor.tenant_id,
            customer_id=cust_id,
            template_id="KILL_SWITCH_CHANGED",
            status_label="ON (digital payments blocked)"
            if kill_switch_on
            else "OFF (digital payments allowed)",
            effective_at=now,
        )
        await self.repo.set_kill_switch(
            KillSwitchCmd(
                actor=actor,
                customer_id=cust_id,
                kill_switch_on=kill_switch_on,
                changed_at=now,
                notice=notice,
            )
        )
        return {"customer_ref": customer_ref, "kill_switch_on": kill_switch_on, "changed_at": now}

    async def set_trusted_contact(
        self,
        *,
        actor: ActorContext,
        customer_ref: str,
        name: str,
        mobile: str,
    ) -> tuple[UUID, datetime, datetime]:
        cust_id = await self.repo.find_customer_id_by_ref(
            tenant_id=actor.tenant_id, external_ref=customer_ref
        )
        if cust_id is None:
            msg = f"Customer {customer_ref!r} not found"
            raise NotFoundError(msg)
        now = self.clock.now()
        eff = now + _COOLING_PERIOD
        keyring = self._keyring()
        blind = BlindIndexer(
            self._key_provider.get_blind_index_key()
            if self._key_provider is not None
            else self.settings.blind_index_key_bytes
        )
        aad = str(actor.tenant_id).encode("utf-8")

        tc_id = await self.repo.upsert_trusted_contact(
            TrustedContactCmd(
                actor=actor,
                customer_id=cust_id,
                contact_name_enc=keyring.encrypt(name, aad=aad),
                contact_mobile_enc=keyring.encrypt(mobile, aad=aad),
                contact_mobile_bidx=blind.digest(IdentifierType.MOBILE, mobile),
                set_at=now,
                effective_from=eff,
                notice=await self._control_notice(
                    tenant_id=actor.tenant_id,
                    customer_id=cust_id,
                    template_id="TRUSTED_CONTACT_CHANGED",
                    status_label="Set (active after the 24-hour cooling period)",
                    effective_at=eff,
                ),
            )
        )
        return tc_id, now, eff

    async def revoke_trusted_contact(
        self,
        *,
        actor: ActorContext,
        customer_ref: str,
    ) -> bool:
        cust_id = await self.repo.find_customer_id_by_ref(
            tenant_id=actor.tenant_id, external_ref=customer_ref
        )
        if cust_id is None:
            msg = f"Customer {customer_ref!r} not found"
            raise NotFoundError(msg)
        now = self.clock.now()
        return await self.repo.revoke_trusted_contact(
            RevokeTrustedContactCmd(
                actor=actor,
                customer_id=cust_id,
                revoked_at=now,
                notice=await self._control_notice(
                    tenant_id=actor.tenant_id,
                    customer_id=cust_id,
                    template_id="TRUSTED_CONTACT_CHANGED",
                    status_label="Removed",
                    effective_at=now,
                ),
            )
        )

    async def whitelist_payee(
        self,
        *,
        actor: ActorContext,
        customer_ref: str,
        payer_account_ref: str,
        payee_identifier: str,
    ) -> tuple[datetime, datetime]:
        blind = BlindIndexer(
            self._key_provider.get_blind_index_key()
            if self._key_provider is not None
            else self.settings.blind_index_key_bytes
        )
        now = self.clock.now()
        payer_ctx = await self.repo.load_payer_context(
            tenant_id=actor.tenant_id,
            account_bidx=blind.digest(IdentifierType.ACCOUNT, payer_account_ref),
            customer_external_ref=customer_ref,
            now=now,
        )
        if payer_ctx is None:
            msg = "Payer account or customer not found"
            raise NotFoundError(msg)
        payee_bidx = resolve_payee_bidx_for_whitelist(payee_identifier, blind)
        eff = now + _COOLING_PERIOD
        await self.repo.whitelist_payee(
            WhitelistPayeeCmd(
                actor=actor,
                payer_account_id=payer_ctx.account_id,
                payee_bidx=payee_bidx,
                whitelisted_at=now,
                whitelist_effective_at=eff,
            )
        )
        return now, eff


class PolicyAdminService:
    """Maker-checker Policy DSL governance and offline replay simulation."""

    def __init__(self, *, repo: PaymentsRepository, clock: Clock) -> None:
        self.repo = repo
        self.clock = clock

    async def list_policies(self, *, tenant_id: UUID) -> list[PolicyRecord]:
        return await self.repo.list_policies(tenant_id=tenant_id)

    async def create_or_update_draft(
        self,
        *,
        tenant_id: UUID,
        content: dict[str, Any],
        actor_user_id: UUID,
        actor: ActorContext,
        expected_version: str | None = None,
    ) -> PolicyRecord:
        compiled = compile_policy(content)
        if expected_version is not None and compiled.version != expected_version:
            msg = "Body policy_version must match path version"
            raise ConflictError(msg)
        existing = await self.repo.get_policy(tenant_id=tenant_id, version=compiled.version)
        if existing is not None and existing.status is not PolicyStatus.DRAFT:
            msg = f"Policy version {compiled.version!r} is already {existing.status}"
            raise ConflictError(msg)

        record = PolicyRecord(
            tenant_id=tenant_id,
            version=compiled.version,
            content=content,
            content_hash=canonical_policy_hash(content),
            status=PolicyStatus.DRAFT,
            simulation=None,
            created_by=actor_user_id,
            approved_by=None,
            created_at=self.clock.now(),
            activated_at=None,
        )
        return await self.repo.upsert_policy(record, actor=actor, at=record.created_at)

    async def simulate_policy(self, *, tenant_id: UUID, version: str, actor: ActorContext) -> PolicyRecord:
        pol = await self.repo.get_policy(tenant_id=tenant_id, version=version)
        if pol is None:
            msg = f"Policy {version!r} not found"
            raise NotFoundError(msg)
        compiled = compile_policy(pol.content)
        recent = await self.repo.list_recent_decision_snapshots(tenant_id=tenant_id, limit=200)
        deltas: dict[str, int] = {}
        changed = 0
        evaluated = 0
        skipped = 0
        for dec in recent:
            stored = dec.feature_snapshot.get("policy_facts")
            if not isinstance(stored, dict):
                # Decisions recorded before policy facts were persisted cannot be replayed
                # faithfully; they are counted, not guessed.
                skipped += 1
                continue
            reasons_raw = dec.feature_snapshot.get("model_top_reasons") or []
            sim_res = evaluate_policy(
                compiled,
                dict(stored),
                model_top_reasons=tuple(str(r) for r in reasons_raw),
            )
            evaluated += 1
            if sim_res.action != dec.action:
                changed += 1
                key = f"{dec.action.value}->{sim_res.action.value}"
                deltas[key] = deltas.get(key, 0) + 1

        sim_report = {
            "sampled_count": len(recent),
            "evaluated_count": evaluated,
            "skipped_without_facts": skipped,
            "changed_count": changed,
            "action_deltas": deltas,
        }
        updated = PolicyRecord(
            tenant_id=pol.tenant_id,
            version=pol.version,
            content=pol.content,
            content_hash=pol.content_hash,
            status=PolicyStatus.PENDING_APPROVAL if pol.status is PolicyStatus.DRAFT else pol.status,
            simulation=sim_report,
            created_by=pol.created_by,
            approved_by=pol.approved_by,
            created_at=pol.created_at,
            activated_at=pol.activated_at,
        )
        return await self.repo.update_policy(
            updated, actor=actor, at=self.clock.now(), action="policy.simulated", expected=pol
        )

    async def approve_policy(
        self, *, tenant_id: UUID, version: str, approver_id: UUID, actor: ActorContext
    ) -> PolicyRecord:
        pol = await self.repo.get_policy(tenant_id=tenant_id, version=version)
        if pol is None:
            msg = f"Policy {version!r} not found"
            raise NotFoundError(msg)
        # A simulated policy may be approved directly or after a shadow evaluation period.
        if pol.status not in (PolicyStatus.PENDING_APPROVAL, PolicyStatus.SHADOW):
            msg = "Policy must pass simulation (PENDING_APPROVAL) before approval"
            raise InvalidStateTransitionError(msg)
        if pol.approved_by is not None:
            msg = "Policy is already approved"
            raise InvalidStateTransitionError(msg)
        if approver_id == pol.created_by:
            msg = "Maker-checker violation: policy approver cannot be its creator"
            raise ForbiddenError(msg)
        updated = PolicyRecord(
            tenant_id=pol.tenant_id,
            version=pol.version,
            content=pol.content,
            content_hash=pol.content_hash,
            status=pol.status,
            simulation=pol.simulation,
            created_by=pol.created_by,
            approved_by=approver_id,
            created_at=pol.created_at,
            activated_at=pol.activated_at,
        )
        return await self.repo.update_policy(
            updated, actor=actor, at=self.clock.now(), action="policy.approved", expected=pol
        )

    async def activate_policy(
        self, *, tenant_id: UUID, version: str, activator_id: UUID, actor: ActorContext
    ) -> PolicyRecord:
        pol = await self.repo.get_policy(tenant_id=tenant_id, version=version)
        if pol is None:
            msg = f"Policy {version!r} not found"
            raise NotFoundError(msg)
        if pol.approved_by is None:
            msg = "Policy requires maker-checker approval before activation"
            raise InvalidStateTransitionError(msg)
        if pol.approved_by == pol.created_by:
            msg = "Maker-checker violation: policy approver cannot be its creator"
            raise ForbiddenError(msg)
        if activator_id == pol.created_by:
            msg = "Maker-checker violation: policy creator cannot activate it"
            raise ForbiddenError(msg)
        if pol.status is PolicyStatus.DRAFT:
            msg = "Policy must pass simulation and approval before activation"
            raise InvalidStateTransitionError(msg)
        if pol.status is PolicyStatus.ACTIVE:
            msg = "Policy is already active"
            raise InvalidStateTransitionError(msg)
        updated = PolicyRecord(
            tenant_id=pol.tenant_id,
            version=pol.version,
            content=pol.content,
            content_hash=pol.content_hash,
            status=PolicyStatus.ACTIVE,
            simulation=pol.simulation,
            created_by=pol.created_by,
            approved_by=pol.approved_by,
            created_at=pol.created_at,
            activated_at=self.clock.now(),
        )
        return await self.repo.update_policy(
            updated, actor=actor, at=self.clock.now(), action="policy.activated", expected=pol
        )

    async def shadow_policy(self, *, tenant_id: UUID, version: str, actor: ActorContext) -> PolicyRecord:
        pol = await self.repo.get_policy(tenant_id=tenant_id, version=version)
        if pol is None:
            msg = f"Policy {version!r} not found"
            raise NotFoundError(msg)
        # Only a simulated, not-yet-live policy may shadow: a DRAFT has no simulation and could
        # never reach approval from SHADOW, and shadowing the ACTIVE policy would leave the tenant
        # with no active policy.
        if pol.status is not PolicyStatus.PENDING_APPROVAL:
            msg = f"Only a simulated (PENDING_APPROVAL) policy can be shadowed, not {pol.status.value}"
            raise InvalidStateTransitionError(msg)
        compile_policy(pol.content)
        updated = PolicyRecord(
            tenant_id=pol.tenant_id,
            version=pol.version,
            content=pol.content,
            content_hash=pol.content_hash,
            status=PolicyStatus.SHADOW,
            simulation=pol.simulation,
            created_by=pol.created_by,
            approved_by=pol.approved_by,
            created_at=pol.created_at,
            activated_at=pol.activated_at,
        )
        return await self.repo.update_policy(
            updated, actor=actor, at=self.clock.now(), action="policy.shadowed", expected=pol
        )


class ModelRegistryService:
    """Platform model registry management."""

    def __init__(self, *, repo: PaymentsRepository, clock: Clock) -> None:
        self.repo = repo
        self.clock = clock

    async def list_models(self) -> list[ModelRecord]:
        return await self.repo.list_models()

    async def register_model(self, params: ModelRegistrationInput, *, actor: ActorContext) -> ModelRecord:
        # A model enters the registry as REGISTERED or SHADOW only. CHAMPION is reached
        # through promote_model, which enforces the artifact-hash gate and retires the
        # previous champion; RETIRED is reached by promotion/rollback, never by registration.
        if params.status not in _REGISTRABLE_MODEL_STATUSES:
            msg = (
                f"Models can only be registered as REGISTERED or SHADOW, not {params.status.value}; "
                "use promotion to make a model CHAMPION"
            )
            raise InvalidStateTransitionError(msg)
        return await self.repo.create_model(
            ModelRecord(
                id=new_id(),
                name=params.name,
                version=params.version,
                kind=params.kind.value,
                format=params.fmt.value,
                artifact_uri=params.artifact_uri,
                artifact_sha256=params.artifact_sha256,
                feature_schema_version=params.feature_schema_version,
                metrics=params.metrics,
                status=params.status.value,
                created_at=self.clock.now(),
                promoted_at=None,
            ),
            actor=actor,
        )

    async def promote_model(self, *, model_id: UUID, actor: ActorContext) -> ModelRecord:
        existing = await self.repo.get_model(model_id)
        if existing is None:
            msg = f"Model {model_id} not found"
            raise NotFoundError(msg)
        if existing.status == ModelStatus.CHAMPION.value:
            msg = f"Model {existing.version!r} is already CHAMPION"
            raise InvalidStateTransitionError(msg)
        if existing.status not in {ModelStatus.REGISTERED.value, ModelStatus.SHADOW.value}:
            msg = f"Cannot promote model from status {existing.status!r} to CHAMPION"
            raise InvalidStateTransitionError(msg)
        if existing.format != ModelFormat.BUILTIN.value and (
            not existing.artifact_sha256 or not existing.artifact_sha256.strip()
        ):
            msg = "External model artifact_sha256 is required before CHAMPION promotion"
            raise InvalidStateTransitionError(msg)
        return await self.repo.promote_model(model_id=model_id, promoted_at=self.clock.now(), actor=actor)
