"""Real-time APP scam scoring and intervention state transition orchestration."""

from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from time import perf_counter
from typing import Any
from uuid import UUID

import structlog

from prahari.core.clock import Clock
from prahari.core.crypto import AesGcmKeyring, BlindIndexer, ConsortiumHasher, KeyProvider, normalise
from prahari.core.errors import (
    ConflictError,
    ForbiddenError,
    InvalidStateTransitionError,
    NotFoundError,
    ValidationError,
)
from prahari.core.ids import new_id
from prahari.core.metrics import (
    DECISIONS_TOTAL,
    DEGRADED_DECISIONS_TOTAL,
    FEATURE_STORE_ERRORS_TOTAL,
    SCORE_LATENCY_SECONDS,
    SCORE_STAGE_SECONDS,
)
from prahari.core.money import Paise, format_inr
from prahari.core.pagination import Page
from prahari.core.timeutil import IST, ensure_utc
from prahari.domain.enums import (
    CounterpartyKind,
    IdentifierType,
    PaymentRail,
    PaymentState,
)
from prahari.domain.features.schema import FEATURE_SCHEMA_VERSION
from prahari.domain.features.streaming import Welford, amount_z
from prahari.domain.payments import (
    InitialScheduleInput,
    PaymentEvent,
    PaymentTransitionInput,
    apply_payment_transition,
    initial_payment_state,
)
from prahari.domain.policy import CompiledPolicy, PolicyEvalResult, compile_policy, evaluate_policy
from prahari.domain.scoring import (
    ModelScoreResult,
    PayeeRiskFused,
    PayerRiskModel,
    SessionSignals,
    fuse_payee_risk,
    risk_band,
)
from prahari.ports.feature_store import (
    FeatureReadQuery,
    FeatureReadResult,
    FeatureStore,
    PaymentAttemptEvent,
    PaymentExecutedEvent,
)
from prahari.ports.notices import NoticeRendererPort
from prahari.ports.payments import (
    ActorContext,
    CreateDecisionCommand,
    CustomerNotice,
    PayerContext,
    PaymentDecisionRecord,
    PaymentEventRecord,
    PaymentsRepository,
    TransitionDecisionCommand,
)
from prahari.settings import Settings

_LOG = structlog.get_logger(__name__)


def _feature_write_failed(kind: str, decision_id: UUID, exc: Exception) -> None:
    """Record a post-commit feature-store failure without PII (decision id and error type only)."""
    FEATURE_STORE_ERRORS_TOTAL.labels(impl=f"post_commit_{kind}").inc()
    _LOG.error(
        "feature_store_write_failed",
        kind=kind,
        decision_id=str(decision_id),
        error_type=type(exc).__name__,
    )


_APP_RAILS: frozenset[PaymentRail] = frozenset(
    {PaymentRail.UPI, PaymentRail.IMPS, PaymentRail.NEFT, PaymentRail.RTGS, PaymentRail.INTRA}
)


def _request_digest(payload: dict[str, Any]) -> bytes:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(raw).digest()


def _resolve_payee_hashes(
    cmd: ScoreInput,
    *,
    blind: BlindIndexer,
    consortium: ConsortiumHasher,
) -> tuple[bytes, bytes | None]:
    if cmd.payee_kind is CounterpartyKind.VPA:
        if cmd.payee_vpa is None:
            msg = "vpa is required for VPA payee"
            raise ValidationError(msg)
        bidx = blind.digest(IdentifierType.VPA, cmd.payee_vpa)
        _, net_id = consortium.net_id(IdentifierType.VPA, cmd.payee_vpa)
        return bidx, net_id
    if cmd.payee_kind is CounterpartyKind.ACCOUNT and cmd.payee_account_number is None:
        msg = "account_number is required for ACCOUNT payee"
        raise ValidationError(msg)
    if cmd.payee_account_number is not None:
        if not cmd.payee_ifsc:
            # Never guess the bank: a default IFSC would attribute another bank's risk.
            msg = "ifsc is required with account_number"
            raise ValidationError(msg)
        target = f"{cmd.payee_ifsc}:{cmd.payee_account_number}"
        bidx = blind.digest(IdentifierType.ACCOUNT, target)
        _, net_id = consortium.net_id(IdentifierType.ACCOUNT, target)
        return bidx, net_id
    if cmd.payee_mobile:
        bidx = blind.digest(IdentifierType.MOBILE, cmd.payee_mobile)
        _, net_id = consortium.net_id(IdentifierType.MOBILE, cmd.payee_mobile)
        return bidx, net_id
    if cmd.payee_vpa:
        # Keyed blind index (R13), never an unkeyed hash of the identifier.
        bidx = blind.digest(IdentifierType.VPA, cmd.payee_vpa)
        _, net_id = consortium.net_id(IdentifierType.VPA, cmd.payee_vpa)
        return bidx, net_id
    msg = f"payee {cmd.payee_kind.value} needs a vpa, mobile or account_number"
    raise ValidationError(msg)


def _build_facts(
    *,
    cmd: ScoreInput,
    payer_ctx: PayerContext,
    payer_score: float,
    payee_res: PayeeRiskFused,
    feat_res: FeatureReadResult,
) -> dict[str, Any]:
    features = feat_res.features
    ist_dt = cmd.initiated_at.astimezone(IST)
    age_years = (ist_dt.year - payer_ctx.birth_year) if payer_ctx.birth_year is not None else None
    welford = Welford(
        n=features.payer_amount_stats_n or 0,
        mean=features.payer_amount_mean_log or 0.0,
        m2=features.payer_amount_m2_log or 0.0,
    )
    return {
        "txn.amount_paise": cmd.amount_paise,
        "txn.rail": cmd.rail.value,
        "txn.is_app_transfer": cmd.rail in _APP_RAILS,
        "txn.hour_ist": ist_dt.hour,
        "txn.channel": cmd.channel,
        "customer.age_years": age_years,
        "customer.is_pwd": payer_ctx.is_pwd,
        "customer.kill_switch_on": payer_ctx.kill_switch_on,
        "customer.has_effective_trusted_contact": payer_ctx.has_effective_trusted_contact,
        "payer.score": payer_score,
        "payer.first_time_payee": bool(features.first_time_payee),
        "payer.out_count_1h": features.out_count_1h or 0,
        "payer.out_sum_24h_paise": features.out_sum_24h_paise or 0,
        "payer.new_payees_7d": features.new_payees_7d or 0,
        "payer.amount_z": amount_z(welford, cmd.amount_paise),
        "payer.liquidity_event_72h": bool(features.liquidity_event_72h),
        "payer.on_active_call": cmd.session.on_active_call,
        "payer.screen_share_active": cmd.session.screen_share_active,
        "payer.remote_access_app": cmd.session.remote_access_app_present,
        "payer.new_device": cmd.session.new_device,
        "payee.score": payee_res.score,
        "payee.consortium_level": features.payee_consortium_level,
        "payee.mobile_risk_level": features.payee_mobile_risk_level,
        "payee.revoked_mobile": bool(features.payee_revoked_mobile),
        "payee.account_age_days": features.payee_account_age_days,
        "payee.whitelisted_effective": bool(features.payee_whitelisted_effective),
        "payee.account_type_class": features.payee_account_type_class or "UNKNOWN",
        "payee.verified_merchant": cmd.payee_verified_merchant or bool(features.payee_verified_merchant),
        "system.degraded": feat_res.degraded,
    }


def warning_template_for(reasons: tuple[str, ...]) -> str:
    """Pick the scam-warning notice template that best matches the policy reasons."""
    if "ON_ACTIVE_CALL" in reasons:
        return "SCAM_WARNING_ON_CALL"
    if "LIQUIDITY_EVENT_72H" in reasons or "AMOUNT_SPIKE" in reasons:
        return "SCAM_WARNING_INVESTMENT"
    return "SCAM_WARNING_NEW_PAYEE"


def build_warning_message(
    renderer: NoticeRendererPort,
    *,
    reasons: tuple[str, ...],
    language: str,
    amount_paise: int,
    helpline: str,
) -> dict[str, Any]:
    """Render the customer warning from the versioned template (R21), never from inline text.

    The renderer falls back to the approved English template when the requested translation is
    missing or not yet approved, and the returned `language` says which one was used.
    """
    rendered = renderer.render(
        template_id=warning_template_for(reasons),
        language=language,
        channel="IN_APP",
        context={"amount_inr": format_inr(Paise(amount_paise)), "helpline": helpline},
    )
    return {"template_id": rendered.template_id, "language": rendered.language, "text": rendered.body}


@dataclass(frozen=True, slots=True)
class ScoreInput:
    """Internal command extracted from ScorePaymentRequest."""

    txn_ref: str
    rail: PaymentRail
    initiated_at: datetime
    payer_account_ref: str
    payer_customer_ref: str
    payee_kind: CounterpartyKind
    payee_vpa: str | None
    payee_ifsc: str | None
    payee_account_number: str | None
    payee_mobile: str | None
    payee_verified_merchant: bool
    amount_paise: int
    channel: str
    session: SessionSignals
    raw_payload: dict[str, Any]


@dataclass(frozen=True, slots=True)
class ScoringConfigDeps:
    """Model, policy, renderer and keys for PaymentScoringService, built by the composition root.

    The application layer never loads YAML or templates itself (R17): `api/v1/deps_b6.py`
    resolves these from adapters and passes them in.
    """

    payer_model: PayerRiskModel
    default_policy: CompiledPolicy
    notice_renderer: NoticeRendererPort
    key_provider: KeyProvider | None = None


class PaymentScoringService:
    """Real-time scoring + S8.1 state transitions backed by FeatureStore and PaymentsRepository."""

    def __init__(
        self,
        *,
        repo: PaymentsRepository,
        feature_store: FeatureStore,
        settings: Settings,
        clock: Clock,
        model_deps: ScoringConfigDeps,
    ) -> None:
        self.repo = repo
        self.feature_store = feature_store
        self.settings = settings
        self.clock = clock
        deps = model_deps
        self._key_provider = deps.key_provider
        self._payer_model = deps.payer_model
        self._notice_renderer: NoticeRendererPort = deps.notice_renderer
        default_policy = deps.default_policy
        self._default_policy = default_policy
        self._compiled_cache: dict[str, CompiledPolicy] = {default_policy.content_hash: default_policy}

    def _compile_cached(self, content_hash: str, content: dict[str, Any]) -> CompiledPolicy:
        cached = self._compiled_cache.get(content_hash)
        if cached is not None:
            return cached
        compiled = compile_policy(content)
        self._compiled_cache[content_hash] = compiled
        return compiled

    def _crypto(self) -> tuple[BlindIndexer, ConsortiumHasher]:
        if self._key_provider is not None:
            return (
                BlindIndexer(self._key_provider.get_blind_index_key()),
                self._key_provider.get_consortium_hasher(),
            )
        return (
            BlindIndexer(self.settings.blind_index_key_bytes),
            ConsortiumHasher(self.settings.consortium_keys, self.settings.CONSORTIUM_ACTIVE_KID),
        )

    def _delay_notice(
        self,
        *,
        tenant_id: UUID,
        language: str,
        score: ScoreInput,
        release_at: datetime,
    ) -> CustomerNotice:
        """Render and encrypt the PAYMENT_DELAYED customer notice (queued with the decision, R19)."""
        rendered = self._notice_renderer.render(
            template_id="PAYMENT_DELAYED",
            language=language,
            channel="IN_APP",
            context={
                "txn_ref": score.txn_ref,
                "amount_inr": format_inr(Paise(score.amount_paise)),
                "release_at_ist": ensure_utc(release_at).astimezone(IST).strftime("%d %b %Y, %I:%M %p"),
                "helpline": self.settings.CYBER_HELPLINE,
            },
        )
        keyring = (
            self._key_provider.get_pii_keyring()
            if self._key_provider is not None
            else AesGcmKeyring(self.settings.pii_keys, self.settings.PII_ACTIVE_KID)
        )
        return CustomerNotice(
            template_id=rendered.template_id,
            template_version=rendered.template_version,
            template_sha256=rendered.template_sha256,
            language=rendered.language,
            body_enc=keyring.encrypt(rendered.body, aad=str(tenant_id).encode("utf-8")),
            due_at=self.clock.now(),
        )

    async def _evaluate_policies(
        self,
        *,
        tenant_id: UUID,
        cmd: ScoreInput,
        payer_ctx: PayerContext,
        risks: tuple[ModelScoreResult, PayeeRiskFused],
        feat_res: FeatureReadResult,
    ) -> tuple[CompiledPolicy, PolicyEvalResult, dict[str, Any], tuple[str, ...]]:
        payer_res, payee_res = risks
        active_pol_rec, shadow_pol_rec = await self.repo.get_active_and_shadow_policies(tenant_id=tenant_id)
        active_policy = (
            self._compile_cached(active_pol_rec.content_hash, active_pol_rec.content)
            if active_pol_rec is not None
            else self._default_policy
        )
        merged_top_reasons = tuple(dict.fromkeys([*payer_res.top_reasons, *payee_res.reasons]))
        facts = _build_facts(
            cmd=cmd,
            payer_ctx=payer_ctx,
            payer_score=payer_res.score,
            payee_res=payee_res,
            feat_res=feat_res,
        )
        pol_res = evaluate_policy(active_policy, facts, model_top_reasons=merged_top_reasons)

        if shadow_pol_rec is not None:
            shadow_compiled = self._compile_cached(shadow_pol_rec.content_hash, shadow_pol_rec.content)
            shadow_res = evaluate_policy(shadow_compiled, facts, model_top_reasons=merged_top_reasons)
            if shadow_res.action != pol_res.action or shadow_res.obligations != pol_res.obligations:
                _LOG.info(
                    "shadow_policy_diff",
                    tenant_id=str(tenant_id),
                    txn_ref=cmd.txn_ref,
                    active_version=active_policy.version,
                    shadow_version=shadow_compiled.version,
                    active_action=pol_res.action.value,
                    shadow_action=shadow_res.action.value,
                )
        return active_policy, pol_res, facts, merged_top_reasons

    async def score_payment(
        self,
        *,
        actor: ActorContext,
        cmd: ScoreInput,
    ) -> tuple[dict[str, Any], bool]:
        """Score a single outgoing payment and persist decision + audit + outbox atomically."""
        t0 = perf_counter()
        req_hash = _request_digest(cmd.raw_payload)

        existing = await self.repo.get_decision_ref(tenant_id=actor.tenant_id, txn_ref=cmd.txn_ref)
        if existing is not None:
            _, stored_hash, stored_body = existing
            if stored_hash != req_hash:
                msg = f"txn_ref {cmd.txn_ref!r} already used with a different payload"
                raise ConflictError(msg)
            return stored_body, True

        blind, consortium = self._crypto()
        payer_acct_bidx = blind.digest(IdentifierType.ACCOUNT, cmd.payer_account_ref)
        now = self.clock.now()
        payer_ctx = await self.repo.load_payer_context(
            tenant_id=actor.tenant_id,
            account_bidx=payer_acct_bidx,
            customer_external_ref=cmd.payer_customer_ref,
            now=now,
        )
        if payer_ctx is None:
            msg = f"Payer account or customer {cmd.payer_customer_ref!r} not found"
            raise NotFoundError(msg)

        payee_bidx, payee_net_id = _resolve_payee_hashes(cmd, blind=blind, consortium=consortium)

        t_feat0 = perf_counter()
        feat_res = await self.feature_store.read_scoring_features(
            FeatureReadQuery(
                tenant_id=actor.tenant_id,
                payer_account_id=payer_ctx.account_id,
                payer_customer_id=payer_ctx.customer_id,
                payee_bidx=payee_bidx,
                payee_net_id=payee_net_id,
                now=now,
            )
        )
        SCORE_STAGE_SECONDS.labels(stage="features").observe(perf_counter() - t_feat0)

        t_model0 = perf_counter()
        age_years = (
            cmd.initiated_at.astimezone(IST).year - payer_ctx.birth_year
            if payer_ctx.birth_year is not None
            else None
        )
        score_kwargs: dict[str, Any] = {
            "features": feat_res.features,
            "amount_paise": cmd.amount_paise,
            "customer_age_years": age_years,
            "hour_ist": cmd.initiated_at.astimezone(IST).hour,
            "session": cmd.session,
        }
        if getattr(self._payer_model, "is_blocking", False):
            # ONNX/SHAP inference is CPU-bound: keep it off the event loop (R18), otherwise
            # one scoring call stalls every other request on the single worker.
            payer_res = await asyncio.to_thread(partial(self._payer_model.score, **score_kwargs))
        else:
            payer_res = self._payer_model.score(**score_kwargs)
        payee_res = fuse_payee_risk(
            local=feat_res.features.payee_local_mule_score,
            consortium=feat_res.features.payee_consortium_level,
            mobile=feat_res.features.payee_mobile_risk_level,
            revoked=bool(feat_res.features.payee_revoked_mobile),
        )
        SCORE_STAGE_SECONDS.labels(stage="model").observe(perf_counter() - t_model0)

        t_pol0 = perf_counter()
        active_policy, pol_res, facts, merged_top_reasons = await self._evaluate_policies(
            tenant_id=actor.tenant_id,
            cmd=cmd,
            payer_ctx=payer_ctx,
            risks=(payer_res, payee_res),
            feat_res=feat_res,
        )
        SCORE_STAGE_SECONDS.labels(stage="policy").observe(perf_counter() - t_pol0)

        schedule = initial_payment_state(
            InitialScheduleInput(
                action=pol_res.action,
                obligations=pol_res.obligations,
                decided_at=now,
                delay_seconds=pol_res.delay_seconds,
                confirm_ttl_seconds=pol_res.confirm_ttl_seconds,
            )
        )
        decision_id = new_id()
        latency_ms = round((perf_counter() - t0) * 1000.0, 2)
        warning_msg = (
            build_warning_message(
                self._notice_renderer,
                reasons=pol_res.reasons,
                language=payer_ctx.preferred_language,
                amount_paise=cmd.amount_paise,
                helpline=self.settings.CYBER_HELPLINE,
            )
            if "WARN" in pol_res.obligations
            else None
        )
        delay_notice = (
            self._delay_notice(
                tenant_id=actor.tenant_id,
                language=payer_ctx.preferred_language,
                score=cmd,
                release_at=schedule.release_at,
            )
            if "DELAY" in pol_res.obligations and schedule.release_at is not None
            else None
        )
        response_body: dict[str, Any] = {
            "decision_id": str(decision_id),
            "action": pol_res.action.value,
            "state": schedule.state.value,
            "obligations": list(pol_res.obligations),
            "delay_seconds": pol_res.delay_seconds if "DELAY" in pol_res.obligations else None,
            "confirm_expires_at": schedule.confirm_expires_at.isoformat()
            if schedule.confirm_expires_at
            else None,
            "release_at": schedule.release_at.isoformat() if schedule.release_at else None,
            "payer_risk": {
                "score": round(payer_res.score, 4),
                "band": risk_band(payer_res.score),
                "model": payer_res.model_label,
            },
            "payee_risk": {
                "score": round(payee_res.score, 4),
                "band": payee_res.band,
                "basis": payee_res.basis,
                "consortium_level": payee_res.consortium_level,
            },
            "reasons": list(pol_res.reasons),
            "customer_message": warning_msg,
            "policy_version": active_policy.version,
            "degraded": feat_res.degraded,
            "server_latency_ms": latency_ms,
        }

        dec_record = PaymentDecisionRecord(
            id=decision_id,
            tenant_id=actor.tenant_id,
            created_at=now,
            txn_ref=cmd.txn_ref,
            payer_account_id=payer_ctx.account_id,
            payer_customer_id=payer_ctx.customer_id,
            payee_bidx=payee_bidx,
            payee_net_id=payee_net_id,
            amount_paise=cmd.amount_paise,
            rail=cmd.rail,
            action=pol_res.action,
            obligations=pol_res.obligations,
            delay_seconds=pol_res.delay_seconds if "DELAY" in pol_res.obligations else None,
            reason_codes=pol_res.reasons,
            payer_score=round(payer_res.score, 4),
            payee_score=round(payee_res.score, 4),
            payer_model=payer_res.model_label,
            payee_model="fusion_v1",
            policy_version=active_policy.version,
            policy_hash=active_policy.content_hash,
            feature_schema_version=FEATURE_SCHEMA_VERSION,
            # The exact policy inputs are kept with the (append-only) snapshot so policy
            # simulation can replay real decisions instead of assuming facts (R1).
            feature_snapshot={
                **feat_res.features.to_dict(),
                "policy_facts": facts,
                "model_top_reasons": list(merged_top_reasons),
            },
            degraded=feat_res.degraded,
            server_latency_ms=latency_ms,
            state=schedule.state,
            state_changed_at=now,
            release_at=schedule.release_at,
            confirm_expires_at=schedule.confirm_expires_at,
            next_deadline_at=schedule.next_deadline_at,
            version=1,
        )
        init_event = PaymentEventRecord(
            id=new_id(),
            tenant_id=actor.tenant_id,
            decision_id=decision_id,
            from_state=None,
            to_state=schedule.state,
            event="scored",
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            effective_at=now,
            recorded_at=now,
            details={"action": pol_res.action.value, "degraded": feat_res.degraded},
        )
        created, persisted_body = await self.repo.save_decision_atomic(
            CreateDecisionCommand(
                decision=dec_record,
                request_hash=req_hash,
                response_body=response_body,
                initial_event=init_event,
                shadow_scores=(),
                audit_actor_type=actor.actor_type,
                audit_actor_id=actor.actor_id,
                request_id=actor.request_id,
                customer_id=payer_ctx.customer_id,
                customer_notice=delay_notice,
            )
        )
        if not created:
            return persisted_body, True

        # The decision is already committed: a feature-store failure must not turn it into a 500
        # (the client would retry and get a replay, so the attempt would be lost silently anyway).
        try:
            await self.feature_store.record_payment_attempt(
                PaymentAttemptEvent(
                    tenant_id=actor.tenant_id,
                    payer_account_id=payer_ctx.account_id,
                    decision_id=decision_id,
                    amount_paise=cmd.amount_paise,
                    payee_bidx=payee_bidx,
                    at=now,
                    is_new_payee=bool(feat_res.features.first_time_payee),
                )
            )
        except Exception as exc:  # best-effort after commit; logged and counted
            _feature_write_failed("payment_attempt", decision_id, exc)

        SCORE_LATENCY_SECONDS.labels(degraded=str(feat_res.degraded).lower()).observe(perf_counter() - t0)
        DECISIONS_TOTAL.labels(action=pol_res.action.value).inc()
        if feat_res.degraded:
            DEGRADED_DECISIONS_TOTAL.inc()

        return response_body, False

    async def get_decision_with_timeline(
        self,
        *,
        tenant_id: UUID,
        decision_id: UUID,
    ) -> tuple[PaymentDecisionRecord, list[PaymentEventRecord]]:
        dec = await self.repo.get_decision(tenant_id=tenant_id, decision_id=decision_id)
        if dec is None:
            msg = "Payment decision not found"
            raise NotFoundError(msg)
        events = await self.repo.list_payment_events(tenant_id=tenant_id, decision_id=decision_id)
        return dec, events

    async def list_decisions(
        self,
        *,
        tenant_id: UUID,
        state: PaymentState | None,
        limit: int,
        cursor: str | None,
    ) -> Page[PaymentDecisionRecord]:
        return await self.repo.list_decisions(tenant_id=tenant_id, state=state, limit=limit, cursor=cursor)

    async def _apply_transition(
        self,
        *,
        actor: ActorContext,
        decision_id: UUID,
        event: PaymentEvent,
        details: dict[str, Any],
    ) -> PaymentDecisionRecord:
        dec = await self.repo.get_decision(tenant_id=actor.tenant_id, decision_id=decision_id)
        if dec is None:
            msg = "Payment decision not found"
            raise NotFoundError(msg)
        now = self.clock.now()
        tr = apply_payment_transition(
            PaymentTransitionInput(
                current_state=dec.state,
                event=event,
                now=now,
                release_at=dec.release_at,
                confirm_expires_at=dec.confirm_expires_at,
                has_delay_obligation=("DELAY" in dec.obligations),
            )
        )
        outbox_topic = (
            tr.side_effect.removeprefix("webhook.") if tr.side_effect.startswith("webhook.") else None
        )
        updated = await self.repo.transition_decision(
            TransitionDecisionCommand(
                tenant_id=actor.tenant_id,
                decision_id=decision_id,
                expected_version=dec.version,
                to_state=tr.to_state,
                state_changed_at=now,
                release_at=tr.release_at,
                confirm_expires_at=tr.confirm_expires_at,
                next_deadline_at=tr.next_deadline_at,
                event_record=PaymentEventRecord(
                    id=new_id(),
                    tenant_id=actor.tenant_id,
                    decision_id=decision_id,
                    from_state=tr.from_state,
                    to_state=tr.to_state,
                    event=event.value,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    effective_at=now,
                    recorded_at=now,
                    details=details,
                ),
                outbox_topic=outbox_topic,
                outbox_payload={"decision_id": str(decision_id), "state": tr.to_state.value},
                request_id=actor.request_id,
            )
        )
        if tr.to_state is PaymentState.EXECUTED:
            try:
                await self.feature_store.record_payment_executed(
                    PaymentExecutedEvent(
                        tenant_id=actor.tenant_id,
                        payer_account_id=dec.payer_account_id,
                        payee_bidx=dec.payee_bidx,
                        amount_paise=dec.amount_paise,
                        at=now,
                    )
                )
            except Exception as exc:  # best-effort after commit; logged and counted
                _feature_write_failed("payment_executed", dec.id, exc)
        return updated

    async def record_outcome(
        self,
        *,
        actor: ActorContext,
        decision_id: UUID,
        outcome: str,
        occurred_at: datetime | None = None,
        rrn: str | None = None,
    ) -> PaymentDecisionRecord:
        ev = PaymentEvent.OUTCOME_EXECUTED if outcome == "EXECUTED" else PaymentEvent.OUTCOME_FAILED
        details: dict[str, Any] = {"outcome": outcome}
        # The rail's own settlement time and RRN are evidence: keep them on the event row.
        if occurred_at is not None:
            details["rail_occurred_at"] = ensure_utc(occurred_at).isoformat()
        if rrn is not None:
            details["rrn"] = rrn
        return await self._apply_transition(
            actor=actor,
            decision_id=decision_id,
            event=ev,
            details=details,
        )

    async def cancel_delayed_payment(
        self,
        *,
        actor: ActorContext,
        decision_id: UUID,
        reason: str | None,
    ) -> PaymentDecisionRecord:
        return await self._apply_transition(
            actor=actor,
            decision_id=decision_id,
            event=PaymentEvent.CUSTOMER_CANCEL,
            details={"reason": reason} if reason else {},
        )

    async def trusted_confirmation(
        self,
        *,
        actor: ActorContext,
        decision_id: UUID,
        decision_choice: str,
        confirmer_mobile: str,
        reason: str | None = None,
    ) -> PaymentDecisionRecord:
        dec = await self.repo.get_decision(tenant_id=actor.tenant_id, decision_id=decision_id)
        if dec is None:
            msg = "Payment decision not found"
            raise NotFoundError(msg)
        if dec.state is not PaymentState.AWAITING_TRUSTED_CONFIRMATION:
            msg = f"Cannot submit trusted confirmation in state {dec.state}"
            raise InvalidStateTransitionError(msg)

        blind_key = (
            self._key_provider.get_blind_index_key()
            if self._key_provider is not None
            else self.settings.blind_index_key_bytes
        )
        blind = BlindIndexer(blind_key)
        conf_bidx = blind.digest(IdentifierType.MOBILE, confirmer_mobile)
        active_bidx = await self.repo.get_active_trusted_contact_bidx(
            tenant_id=actor.tenant_id,
            customer_id=dec.payer_customer_id,
            now=self.clock.now(),
        )
        if active_bidx is None or active_bidx != conf_bidx:
            msg = "Confirmer does not match customer's active effective trusted contact"
            raise ForbiddenError(msg)

        ev = PaymentEvent.TRUSTED_CONFIRM if decision_choice == "CONFIRM" else PaymentEvent.TRUSTED_REJECT
        return await self._apply_transition(
            actor=actor,
            decision_id=decision_id,
            event=ev,
            details={"reason": reason} if reason else {},
        )

    async def review_held_payment(
        self,
        *,
        actor: ActorContext,
        decision_id: UUID,
        decision_choice: str,
        reason: str,
    ) -> PaymentDecisionRecord:
        ev = PaymentEvent.ANALYST_RELEASE if decision_choice == "RELEASE" else PaymentEvent.ANALYST_DECLINE
        return await self._apply_transition(
            actor=actor,
            decision_id=decision_id,
            event=ev,
            details={"reason": reason},
        )


def resolve_payee_bidx_for_whitelist(identifier: str, blind: BlindIndexer) -> bytes:
    """Resolve VPA or IFSC:account_number identifier into blind index for whitelisting."""
    if "@" in identifier:
        return blind.digest(IdentifierType.VPA, identifier)
    if ":" in identifier:
        return blind.digest(IdentifierType.ACCOUNT, identifier)
    try:
        normalise(IdentifierType.MOBILE, identifier)
        return blind.digest(IdentifierType.MOBILE, identifier)
    except ValidationError:
        msg = "payee_identifier must be a valid VPA, IFSC:account_number, or mobile number"
        raise ValidationError(msg) from None
