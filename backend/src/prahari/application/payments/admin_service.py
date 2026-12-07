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
from prahari.domain.enums import (
    IdentifierType,
    ModelFormat,
    ModelKind,
    ModelStatus,
    PolicyStatus,
)
from prahari.domain.policy import canonical_policy_hash, compile_policy, evaluate_policy
from prahari.ports.payments import (
    ActorContext,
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
    ) -> None:
        self.repo = repo
        self.settings = settings
        self.clock = clock
        self._key_provider = key_provider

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
        await self.repo.set_kill_switch(
            KillSwitchCmd(
                actor=actor,
                customer_id=cust_id,
                kill_switch_on=kill_switch_on,
                changed_at=now,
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
        keyring = (
            self._key_provider.get_pii_keyring()
            if self._key_provider is not None
            else AesGcmKeyring(self.settings.pii_keys, self.settings.PII_ACTIVE_KID)
        )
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
        return await self.repo.revoke_trusted_contact(
            RevokeTrustedContactCmd(
                actor=actor,
                customer_id=cust_id,
                revoked_at=self.clock.now(),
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
        return await self.repo.upsert_policy(record)

    async def simulate_policy(self, *, tenant_id: UUID, version: str) -> PolicyRecord:
        pol = await self.repo.get_policy(tenant_id=tenant_id, version=version)
        if pol is None:
            msg = f"Policy {version!r} not found"
            raise NotFoundError(msg)
        compiled = compile_policy(pol.content)
        recent = await self.repo.list_recent_decision_snapshots(tenant_id=tenant_id, limit=200)
        deltas: dict[str, int] = {}
        changed = 0
        for dec in recent:
            snap = dec.feature_snapshot
            facts: dict[str, Any] = {
                "txn.amount_paise": dec.amount_paise,
                "txn.rail": dec.rail.value,
                "txn.is_app_transfer": dec.rail.value in {"UPI", "IMPS", "NEFT", "RTGS", "INTRA"},
                "txn.hour_ist": 12,
                "txn.channel": "MOBILE_APP",
                "customer.age_years": None,
                "customer.kill_switch_on": False,
                "customer.has_effective_trusted_contact": False,
                "payer.score": dec.payer_score,
                "payer.first_time_payee": bool(snap.get("first_time_payee", False)),
                "payer.out_count_1h": int(snap.get("out_count_1h") or 0),
                "payer.out_sum_24h_paise": int(snap.get("out_sum_24h_paise") or 0),
                "payer.new_payees_7d": int(snap.get("new_payees_7d") or 0),
                "payer.amount_z": None,
                "payer.liquidity_event_72h": bool(snap.get("liquidity_event_72h", False)),
                "payer.on_active_call": False,
                "payer.screen_share_active": False,
                "payer.remote_access_app": False,
                "payer.new_device": False,
                "payee.score": dec.payee_score or 0.0,
                "payee.consortium_level": snap.get("payee_consortium_level"),
                "payee.mobile_risk_level": snap.get("payee_mobile_risk_level"),
                "payee.revoked_mobile": bool(snap.get("payee_revoked_mobile", False)),
                "payee.account_age_days": snap.get("payee_account_age_days"),
                "payee.whitelisted_effective": bool(snap.get("payee_whitelisted_effective", False)),
                "payee.account_type_class": snap.get("payee_account_type_class") or "UNKNOWN",
                "payee.verified_merchant": bool(snap.get("payee_verified_merchant", False)),
                "system.degraded": dec.degraded,
            }
            facts["customer.is_pwd"] = False
            sim_res = evaluate_policy(compiled, facts)
            if sim_res.action != dec.action:
                changed += 1
                key = f"{dec.action.value}->{sim_res.action.value}"
                deltas[key] = deltas.get(key, 0) + 1

        sim_report = {"evaluated_count": len(recent), "changed_count": changed, "action_deltas": deltas}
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
        return await self.repo.update_policy(updated)

    async def approve_policy(self, *, tenant_id: UUID, version: str, approver_id: UUID) -> PolicyRecord:
        pol = await self.repo.get_policy(tenant_id=tenant_id, version=version)
        if pol is None:
            msg = f"Policy {version!r} not found"
            raise NotFoundError(msg)
        if pol.status is not PolicyStatus.PENDING_APPROVAL:
            msg = "Policy must pass simulation (PENDING_APPROVAL) before approval"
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
        return await self.repo.update_policy(updated)

    async def activate_policy(self, *, tenant_id: UUID, version: str, activator_id: UUID) -> PolicyRecord:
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
        if pol.status is PolicyStatus.DRAFT:
            msg = "Policy must pass simulation and approval before activation"
            raise InvalidStateTransitionError(msg)
        if activator_id == pol.created_by and pol.approved_by is None:  # pragma: no cover
            msg = "Maker-checker violation"
            raise ForbiddenError(msg)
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
        return await self.repo.update_policy(updated)

    async def shadow_policy(self, *, tenant_id: UUID, version: str) -> PolicyRecord:
        pol = await self.repo.get_policy(tenant_id=tenant_id, version=version)
        if pol is None:
            msg = f"Policy {version!r} not found"
            raise NotFoundError(msg)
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
        return await self.repo.update_policy(updated)


class ModelRegistryService:
    """Platform model registry management."""

    def __init__(self, *, repo: PaymentsRepository, clock: Clock) -> None:
        self.repo = repo
        self.clock = clock

    async def list_models(self) -> list[ModelRecord]:
        return await self.repo.list_models()

    async def register_model(self, params: ModelRegistrationInput) -> ModelRecord:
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
            )
        )

    async def promote_model(self, *, model_id: UUID) -> ModelRecord:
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
        return await self.repo.promote_model(model_id=model_id, promoted_at=self.clock.now())
