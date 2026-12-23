"""Deterministic in-memory PaymentsRepository for Phase B6 unit and API tests."""

from __future__ import annotations

import copy
from datetime import datetime
from typing import Any
from uuid import UUID

from prahari.core.crypto import constant_time_eq
from prahari.core.errors import ConflictError, NotFoundError
from prahari.core.ids import new_id
from prahari.core.pagination import Page, decode_cursor, encode_cursor
from prahari.domain.audit import GENESIS_PREV_HASH, AuditBody, AuditChainRow, compute_audit_hash
from prahari.domain.enums import PaymentState, PolicyStatus
from prahari.ports.payments import (
    ActorContext,
    CreateDecisionCommand,
    KillSwitchCmd,
    ModelRecord,
    PayerContext,
    PaymentDecisionRecord,
    PaymentEventRecord,
    PolicyRecord,
    RevokeTrustedContactCmd,
    TransitionDecisionCommand,
    TrustedContactCmd,
    WhitelistPayeeCmd,
)


class InMemoryPaymentsRepository:
    """In-memory PaymentsRepository supporting customers, decisions, policies, models, and audit."""

    def __init__(self, cursor_signing_key: bytes = b"k" * 32) -> None:
        self._cursor_key = cursor_signing_key
        # (tenant_id, account_bidx) -> account tuple
        self.customers: dict[tuple[UUID, str], dict[str, Any]] = {}
        self.customers_by_id: dict[tuple[UUID, UUID], dict[str, Any]] = {}
        # (tenant_id, customer_id, CustomerNotice) queued with control changes, as the DB repo does.
        self.customer_notices: list[tuple[UUID, UUID, Any]] = []
        self.accounts: dict[tuple[UUID, bytes], dict[str, Any]] = {}
        self.trusted_contacts: list[dict[str, Any]] = []
        self.whitelists: dict[tuple[UUID, UUID, bytes], datetime] = {}

        self.decision_refs: dict[tuple[UUID, str], tuple[UUID, bytes, dict[str, Any]]] = {}
        self.decisions: dict[tuple[UUID, UUID], PaymentDecisionRecord] = {}
        self.events: dict[tuple[UUID, UUID], list[PaymentEventRecord]] = {}
        self.outbox: list[dict[str, Any]] = []
        self.audit_rows: dict[UUID, list[AuditChainRow]] = {}
        self.policies: dict[tuple[UUID, str], PolicyRecord] = {}
        # (action, entity_type, entity_id, actor_id, occurred_at) mirrors repo-written audit_log rows.
        self.lifecycle_audit: list[tuple[str, str, str, str, datetime]] = []
        self.models: dict[UUID, ModelRecord] = {}

    def seed_customer_account(
        self,
        *,
        tenant_id: UUID,
        external_ref: str,
        account_bidx: bytes,
        meta: dict[str, Any] | None = None,
    ) -> tuple[UUID, UUID]:
        """Seed customer and account into fake storage."""
        opts = meta or {}
        customer_id = opts.get("customer_id") or new_id()
        account_id = opts.get("account_id") or new_id()
        cust = {
            "id": customer_id,
            "tenant_id": tenant_id,
            "external_ref": external_ref,
            "birth_year": opts.get("birth_year", 1990),
            "is_pwd": bool(opts.get("is_pwd", False)),
            "kill_switch_on": bool(opts.get("kill_switch_on", False)),
            "preferred_language": opts.get("preferred_language", "en"),
        }
        self.customers[(tenant_id, external_ref)] = cust
        self.customers_by_id[(tenant_id, customer_id)] = cust
        self.accounts[(tenant_id, account_bidx)] = {
            "account_id": account_id,
            "customer_id": customer_id,
            "external_ref": external_ref,
        }
        return customer_id, account_id

    def _append_audit(
        self,
        *,
        actor: ActorContext,
        occurred_at: datetime,
        action: str,
        entity: tuple[str, str],
        payload: dict[str, Any],
    ) -> None:
        entity_type, entity_id = entity
        chain = self.audit_rows.setdefault(actor.tenant_id, [])
        seq = chain[-1].seq + 1 if chain else 1
        prev_hash = chain[-1].hash if chain else GENESIS_PREV_HASH
        body = AuditBody(
            tenant_id=actor.tenant_id,
            seq=seq,
            occurred_at=occurred_at,
            actor_type=actor.actor_type.value,
            actor_id=actor.actor_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            request_id=actor.request_id,
            payload=payload,
        )
        entry_hash = compute_audit_hash(prev_hash, body)
        chain.append(
            AuditChainRow(
                seq=seq,
                occurred_at=occurred_at,
                tenant_id=actor.tenant_id,
                actor_type=actor.actor_type.value,
                actor_id=actor.actor_id,
                action=action,
                entity_type=entity_type,
                entity_id=entity_id,
                request_id=actor.request_id,
                payload=payload,
                prev_hash=prev_hash,
                hash=entry_hash,
            )
        )

    async def load_payer_context(
        self,
        *,
        tenant_id: UUID,
        account_bidx: bytes,
        customer_external_ref: str,
        now: datetime,
    ) -> PayerContext | None:
        acct = self.accounts.get((tenant_id, account_bidx))
        if acct is None or acct["external_ref"] != customer_external_ref:
            return None
        cust = self.customers.get((tenant_id, customer_external_ref))
        if cust is None:
            return None
        tc_bidx = await self.get_active_trusted_contact_bidx(
            tenant_id=tenant_id,
            customer_id=cust["id"],
            now=now,
        )
        return PayerContext(
            account_id=acct["account_id"],
            customer_id=cust["id"],
            customer_external_ref=customer_external_ref,
            birth_year=cust["birth_year"],
            is_pwd=cust["is_pwd"],
            kill_switch_on=cust["kill_switch_on"],
            preferred_language=cust["preferred_language"],
            has_effective_trusted_contact=(tc_bidx is not None),
            active_trusted_contact_mobile_bidx=tc_bidx,
        )

    async def get_active_trusted_contact_bidx(
        self,
        *,
        tenant_id: UUID,
        customer_id: UUID,
        now: datetime,
    ) -> bytes | None:
        matches = [
            tc
            for tc in self.trusted_contacts
            if tc["tenant_id"] == tenant_id
            and tc["customer_id"] == customer_id
            and tc["revoked_at"] is None
            and tc["effective_from"] <= now
        ]
        if not matches:
            return None
        latest = max(matches, key=lambda item: item["set_at"])
        return bytes(latest["contact_mobile_bidx"])

    async def get_decision_ref(
        self,
        *,
        tenant_id: UUID,
        txn_ref: str,
    ) -> tuple[UUID, bytes, dict[str, Any]] | None:
        return self.decision_refs.get((tenant_id, txn_ref))

    async def save_decision_atomic(self, cmd: CreateDecisionCommand) -> tuple[bool, dict[str, Any]]:
        d = cmd.decision
        key = (d.tenant_id, d.txn_ref)
        existing = self.decision_refs.get(key)
        if existing is not None:
            _, req_hash, resp = existing
            if not constant_time_eq(req_hash, cmd.request_hash):
                raise ConflictError(f"txn_ref {d.txn_ref!r} already used with a different payload")
            return False, copy.deepcopy(resp)

        self.decision_refs[key] = (d.id, cmd.request_hash, copy.deepcopy(cmd.response_body))
        self.decisions[(d.tenant_id, d.id)] = d
        self.events[(d.tenant_id, d.id)] = [cmd.initial_event]
        self.outbox.append(
            {
                "id": new_id(),
                "tenant_id": d.tenant_id,
                "topic": "payment.decided",
                "payload": {"decision_id": str(d.id), "action": d.action.value, "state": d.state.value},
            }
        )
        if cmd.customer_notice is not None and cmd.customer_id is not None:
            self.customer_notices.append((d.tenant_id, cmd.customer_id, cmd.customer_notice))
        self._append_audit(
            actor=ActorContext(
                tenant_id=d.tenant_id,
                actor_type=cmd.audit_actor_type,
                actor_id=cmd.audit_actor_id,
                request_id=cmd.request_id,
            ),
            occurred_at=d.created_at,
            action="payment.scored",
            entity=("PAYMENT_DECISION", str(d.id)),
            payload={"action": d.action.value, "state": d.state.value, "policy_version": d.policy_version},
        )
        return True, copy.deepcopy(cmd.response_body)

    async def get_decision(self, *, tenant_id: UUID, decision_id: UUID) -> PaymentDecisionRecord | None:
        return self.decisions.get((tenant_id, decision_id))

    async def list_payment_events(self, *, tenant_id: UUID, decision_id: UUID) -> list[PaymentEventRecord]:
        return list(self.events.get((tenant_id, decision_id), []))

    async def list_decisions(
        self,
        *,
        tenant_id: UUID,
        state: PaymentState | None,
        limit: int,
        cursor: str | None,
    ) -> Page[PaymentDecisionRecord]:
        items = [
            d
            for (tid, _), d in self.decisions.items()
            if tid == tenant_id and (state is None or d.state is state)
        ]
        items.sort(key=lambda d: (d.created_at, d.id), reverse=True)
        if cursor is not None:
            pos_created_at, pos_id = decode_cursor(cursor, self._cursor_key)
            items = [d for d in items if (d.created_at, d.id) < (pos_created_at, pos_id)]
        has_more = len(items) > limit
        sliced = items[:limit]
        next_cur = (
            encode_cursor(sliced[-1].created_at, sliced[-1].id, self._cursor_key)
            if has_more and sliced
            else None
        )
        return Page(items=sliced, next_cursor=next_cur, has_more=has_more)

    async def transition_decision(self, cmd: TransitionDecisionCommand) -> PaymentDecisionRecord:
        cur = self.decisions.get((cmd.tenant_id, cmd.decision_id))
        if cur is None or cur.version != cmd.expected_version:
            raise ConflictError("Concurrent update conflict")
        updated = PaymentDecisionRecord(
            id=cur.id,
            tenant_id=cur.tenant_id,
            created_at=cur.created_at,
            txn_ref=cur.txn_ref,
            payer_account_id=cur.payer_account_id,
            payer_customer_id=cur.payer_customer_id,
            payee_bidx=cur.payee_bidx,
            payee_net_id=cur.payee_net_id,
            amount_paise=cur.amount_paise,
            rail=cur.rail,
            action=cur.action,
            obligations=cur.obligations,
            delay_seconds=cur.delay_seconds,
            reason_codes=cur.reason_codes,
            payer_score=cur.payer_score,
            payee_score=cur.payee_score,
            payer_model=cur.payer_model,
            payee_model=cur.payee_model,
            policy_version=cur.policy_version,
            policy_hash=cur.policy_hash,
            feature_schema_version=cur.feature_schema_version,
            feature_snapshot=cur.feature_snapshot,
            degraded=cur.degraded,
            server_latency_ms=cur.server_latency_ms,
            state=cmd.to_state,
            state_changed_at=cmd.state_changed_at,
            release_at=cmd.release_at,
            confirm_expires_at=cmd.confirm_expires_at,
            next_deadline_at=cmd.next_deadline_at,
            version=cur.version + 1,
        )
        self.decisions[(cmd.tenant_id, cmd.decision_id)] = updated
        self.events[(cmd.tenant_id, cmd.decision_id)].append(cmd.event_record)
        if cmd.outbox_topic:
            self.outbox.append({"id": new_id(), "tenant_id": cmd.tenant_id, "topic": cmd.outbox_topic})
        self._append_audit(
            actor=ActorContext(
                tenant_id=cmd.tenant_id,
                actor_type=cmd.event_record.actor_type,
                actor_id=cmd.event_record.actor_id,
                request_id=cmd.request_id,
            ),
            occurred_at=cmd.state_changed_at,
            action=f"payment.{cmd.event_record.event}",
            entity=("PAYMENT_DECISION", str(cmd.decision_id)),
            payload={"from": cmd.event_record.from_state, "to": cmd.to_state.value},
        )
        return updated

    async def find_customer_id_by_ref(self, *, tenant_id: UUID, external_ref: str) -> UUID | None:
        cust = self.customers.get((tenant_id, external_ref))
        return cust["id"] if cust else None

    async def get_customer_language(self, *, tenant_id: UUID, customer_id: UUID) -> str:
        cust = self.customers_by_id.get((tenant_id, customer_id))
        return str(cust["preferred_language"]) if cust else "en"

    async def set_kill_switch(self, cmd: KillSwitchCmd) -> None:
        cust = self.customers_by_id.get((cmd.actor.tenant_id, cmd.customer_id))
        if cust is None:
            msg = "Customer not found"
            raise NotFoundError(msg)
        cust["kill_switch_on"] = cmd.kill_switch_on
        self._append_audit(
            actor=cmd.actor,
            occurred_at=cmd.changed_at,
            action="customer.kill_switch",
            entity=("CUSTOMER", str(cmd.customer_id)),
            payload={"kill_switch_on": cmd.kill_switch_on},
        )
        if cmd.notice is not None:
            self.customer_notices.append((cmd.actor.tenant_id, cmd.customer_id, cmd.notice))

    async def upsert_trusted_contact(self, cmd: TrustedContactCmd) -> UUID:
        actor = cmd.actor
        for tc in self.trusted_contacts:
            if (
                tc["tenant_id"] == actor.tenant_id
                and tc["customer_id"] == cmd.customer_id
                and tc["revoked_at"] is None
            ):
                tc["revoked_at"] = cmd.set_at
        tc_id = new_id()
        self.trusted_contacts.append(
            {
                "id": tc_id,
                "tenant_id": actor.tenant_id,
                "customer_id": cmd.customer_id,
                "contact_name_enc": cmd.contact_name_enc,
                "contact_mobile_enc": cmd.contact_mobile_enc,
                "contact_mobile_bidx": cmd.contact_mobile_bidx,
                "set_at": cmd.set_at,
                "effective_from": cmd.effective_from,
                "revoked_at": None,
            }
        )
        self._append_audit(
            actor=actor,
            occurred_at=cmd.set_at,
            action="customer.trusted_contact_set",
            entity=("TRUSTED_CONTACT", str(tc_id)),
            payload={"customer_id": str(cmd.customer_id)},
        )
        if cmd.notice is not None:
            self.customer_notices.append((actor.tenant_id, cmd.customer_id, cmd.notice))
        return tc_id

    async def revoke_trusted_contact(self, cmd: RevokeTrustedContactCmd) -> bool:
        changed = False
        for tc in self.trusted_contacts:
            if (
                tc["tenant_id"] == cmd.actor.tenant_id
                and tc["customer_id"] == cmd.customer_id
                and tc["revoked_at"] is None
            ):
                tc["revoked_at"] = cmd.revoked_at
                changed = True
        if changed and cmd.notice is not None:
            self.customer_notices.append((cmd.actor.tenant_id, cmd.customer_id, cmd.notice))
        return changed

    async def whitelist_payee(self, cmd: WhitelistPayeeCmd) -> None:
        self.whitelists[(cmd.actor.tenant_id, cmd.payer_account_id, cmd.payee_bidx)] = (
            cmd.whitelist_effective_at
        )
        self._append_audit(
            actor=cmd.actor,
            occurred_at=cmd.whitelisted_at,
            action="payee.whitelisted",
            entity=("ACCOUNT", str(cmd.payer_account_id)),
            payload={"whitelist_effective_at": cmd.whitelist_effective_at.isoformat()},
        )

    async def list_policies(self, *, tenant_id: UUID) -> list[PolicyRecord]:
        return [p for (tid, _), p in self.policies.items() if tid == tenant_id]

    async def get_active_and_shadow_policies(
        self, *, tenant_id: UUID
    ) -> tuple[PolicyRecord | None, PolicyRecord | None]:
        active = next(
            (
                p
                for (tid, _), p in self.policies.items()
                if tid == tenant_id and p.status is PolicyStatus.ACTIVE
            ),
            None,
        )
        shadow = next(
            (
                p
                for (tid, _), p in self.policies.items()
                if tid == tenant_id and p.status is PolicyStatus.SHADOW
            ),
            None,
        )
        return active, shadow

    async def get_policy(self, *, tenant_id: UUID, version: str) -> PolicyRecord | None:
        return self.policies.get((tenant_id, version))

    async def upsert_policy(self, record: PolicyRecord, *, actor: ActorContext, at: datetime) -> PolicyRecord:
        self.policies[(record.tenant_id, record.version)] = record
        self.lifecycle_audit.append(("policy.draft_saved", "POLICY", record.version, actor.actor_id, at))
        return record

    async def update_policy(
        self,
        record: PolicyRecord,
        *,
        actor: ActorContext,
        action: str,
        at: datetime,
        expected: PolicyRecord | None = None,
    ) -> PolicyRecord:
        if expected is not None:
            cur = self.policies.get((record.tenant_id, record.version))
            if cur is None or cur.status is not expected.status or cur.approved_by != expected.approved_by:
                msg = f"Policy {record.version} changed concurrently; reload and retry"
                raise ConflictError(msg)
        self.lifecycle_audit.append((action, "POLICY", record.version, actor.actor_id, at))
        if record.status is PolicyStatus.ACTIVE:
            for (tid, ver), existing in list(self.policies.items()):
                if (
                    tid == record.tenant_id
                    and ver != record.version
                    and existing.status is PolicyStatus.ACTIVE
                ):
                    self.policies[(tid, ver)] = PolicyRecord(
                        tenant_id=existing.tenant_id,
                        version=existing.version,
                        content=existing.content,
                        content_hash=existing.content_hash,
                        status=PolicyStatus.RETIRED,
                        simulation=existing.simulation,
                        created_by=existing.created_by,
                        approved_by=existing.approved_by,
                        created_at=existing.created_at,
                        activated_at=existing.activated_at,
                    )
        self.policies[(record.tenant_id, record.version)] = record
        return record

    async def list_recent_decision_snapshots(
        self, *, tenant_id: UUID, limit: int = 200
    ) -> list[PaymentDecisionRecord]:
        return [d for (tid, _), d in list(self.decisions.items()) if tid == tenant_id][:limit]

    async def list_models(self) -> list[ModelRecord]:
        return list(self.models.values())

    async def create_model(self, model: ModelRecord, *, actor: ActorContext) -> ModelRecord:
        self.models[model.id] = model
        self.lifecycle_audit.append(
            ("model.registered", "MODEL", str(model.id), actor.actor_id, model.created_at)
        )
        return model

    async def get_model(self, model_id: UUID) -> ModelRecord | None:
        return self.models.get(model_id)

    async def promote_model(
        self, *, model_id: UUID, promoted_at: datetime, actor: ActorContext
    ) -> ModelRecord:
        self.lifecycle_audit.append(("model.promoted", "MODEL", str(model_id), actor.actor_id, promoted_at))
        target = self.models.get(model_id)
        if target is None:
            raise NotFoundError("Model not found")
        for mid, m in list(self.models.items()):
            if m.kind == target.kind and m.status == "CHAMPION":
                self.models[mid] = ModelRecord(
                    id=m.id,
                    name=m.name,
                    version=m.version,
                    kind=m.kind,
                    format=m.format,
                    artifact_uri=m.artifact_uri,
                    artifact_sha256=m.artifact_sha256,
                    feature_schema_version=m.feature_schema_version,
                    metrics=m.metrics,
                    status="RETIRED",
                    created_at=m.created_at,
                    promoted_at=m.promoted_at,
                )
        promoted = ModelRecord(
            id=target.id,
            name=target.name,
            version=target.version,
            kind=target.kind,
            format=target.format,
            artifact_uri=target.artifact_uri,
            artifact_sha256=target.artifact_sha256,
            feature_schema_version=target.feature_schema_version,
            metrics=target.metrics,
            status="CHAMPION",
            created_at=target.created_at,
            promoted_at=promoted_at,
        )
        self.models[model_id] = promoted
        return promoted
