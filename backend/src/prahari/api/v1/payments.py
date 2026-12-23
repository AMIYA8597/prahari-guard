"""Real-time payment scoring, intervention state transitions, and query routers."""

from __future__ import annotations

import json
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response

from prahari.api.idempotency import run_idempotent
from prahari.api.schemas.payments import (
    PaymentCancelRequest,
    PaymentDecisionDetailOut,
    PaymentDecisionListOut,
    PaymentEventOut,
    PaymentOutcomeRequest,
    PaymentReviewRequest,
    ScorePaymentRequest,
    ScorePaymentResponse,
    TrustedConfirmRequest,
)
from prahari.api.security import require
from prahari.api.v1.deps_b6 import actor_from_principal, get_scoring_service
from prahari.application.payments.scoring_service import ScoreInput
from prahari.domain.authz import Permission, Principal
from prahari.domain.enums import PaymentState
from prahari.domain.scoring import SessionSignals
from prahari.ports.payments import ActorContext, PaymentDecisionRecord, PaymentEventRecord

router = APIRouter(prefix="/v1/payments", tags=["payments"])


def _actor(request: Request, principal: Principal) -> ActorContext:
    actor_type, actor_id = actor_from_principal(principal)
    return ActorContext(
        tenant_id=principal.tenant_id,
        actor_type=actor_type,
        actor_id=actor_id,
        request_id=getattr(request.state, "request_id", None),
    )


def _to_detail_dto(
    dec: PaymentDecisionRecord,
    events: list[PaymentEventRecord] = (),  # type: ignore[assignment]
) -> PaymentDecisionDetailOut:
    return PaymentDecisionDetailOut(
        id=dec.id,
        txn_ref=dec.txn_ref,
        created_at=dec.created_at,
        payer_account_id=dec.payer_account_id,
        payer_customer_id=dec.payer_customer_id,
        amount_paise=dec.amount_paise,
        rail=dec.rail,
        action=dec.action,
        obligations=list(dec.obligations),
        delay_seconds=dec.delay_seconds,
        reason_codes=list(dec.reason_codes),
        payer_score=dec.payer_score,
        payee_score=dec.payee_score,
        policy_version=dec.policy_version,
        state=dec.state,
        state_changed_at=dec.state_changed_at,
        release_at=dec.release_at,
        confirm_expires_at=dec.confirm_expires_at,
        next_deadline_at=dec.next_deadline_at,
        degraded=dec.degraded,
        version=dec.version,
        timeline=[
            PaymentEventOut(
                id=e.id,
                from_state=e.from_state,
                to_state=e.to_state,
                event=e.event,
                actor_type=e.actor_type,
                actor_id=e.actor_id,
                effective_at=e.effective_at,
                recorded_at=e.recorded_at,
                details=e.details,
            )
            for e in events
        ],
    )


@router.post("/score", response_model=ScorePaymentResponse)
async def score_payment(
    request: Request,
    payload: ScorePaymentRequest,
    principal: Annotated[Principal, Depends(require(Permission.PAYMENTS_SCORE))],
) -> Response:
    """Score outgoing payment synchronously (idempotent on `txn_ref`)."""
    svc = get_scoring_service(request)
    body_dict, replayed = await svc.score_payment(
        actor=_actor(request, principal),
        cmd=ScoreInput(
            txn_ref=payload.txn_ref,
            rail=payload.rail,
            initiated_at=payload.initiated_at,
            payer_account_ref=payload.payer.account_ref,
            payer_customer_ref=payload.payer.customer_ref,
            payee_kind=payload.payee.kind,
            payee_vpa=payload.payee.vpa,
            payee_ifsc=payload.payee.ifsc,
            payee_account_number=payload.payee.account_number,
            payee_mobile=payload.payee.mobile,
            payee_verified_merchant=payload.payee.verified_merchant,
            amount_paise=payload.amount_paise,
            channel=payload.channel.value,
            session=SessionSignals(
                new_device=payload.session.new_device,
                on_active_call=payload.session.on_active_call,
                call_duration_seconds=payload.session.call_duration_seconds,
                screen_share_active=payload.session.screen_share_active,
                remote_access_app_present=payload.session.remote_access_app_present,
            ),
            raw_payload=payload.model_dump(mode="json"),
        ),
    )
    headers = {"Server-Timing": f"score;dur={body_dict['server_latency_ms']}"}
    if replayed:
        headers["Idempotent-Replayed"] = "true"
    return Response(
        content=json.dumps(body_dict, separators=(",", ":"), ensure_ascii=False, allow_nan=False),
        status_code=200,
        media_type="application/json",
        headers=headers,
    )


@router.post("/{decision_id}/outcome", response_model=PaymentDecisionDetailOut)
async def record_payment_outcome(
    request: Request,
    decision_id: UUID,
    payload: PaymentOutcomeRequest,
    principal: Annotated[Principal, Depends(require(Permission.PAYMENTS_OUTCOME))],
) -> Response:
    """Record rail settlement outcome (`EXECUTED` / `FAILED`) from `APPROVED`."""
    svc = get_scoring_service(request)
    actor = _actor(request, principal)

    async def _exec() -> dict[str, Any]:
        updated = await svc.record_outcome(
            actor=actor,
            decision_id=decision_id,
            outcome=payload.outcome,
            occurred_at=payload.occurred_at,
            rrn=payload.rrn,
        )
        return _to_detail_dto(updated).model_dump(mode="json")

    return await run_idempotent(
        request=request,
        principal=principal,
        body_dict=payload.model_dump(mode="json"),
        status_code=200,
        handler=_exec,
    )


@router.post("/{decision_id}/cancel", response_model=PaymentDecisionDetailOut)
async def cancel_delayed_payment(
    request: Request,
    decision_id: UUID,
    payload: PaymentCancelRequest,
    principal: Annotated[Principal, Depends(require(Permission.PAYMENTS_CUSTOMER))],
) -> Response:
    """Cancel a `DELAYED` payment before `release_at`."""
    svc = get_scoring_service(request)
    actor = _actor(request, principal)

    async def _exec() -> dict[str, Any]:
        updated = await svc.cancel_delayed_payment(
            actor=actor,
            decision_id=decision_id,
            reason=payload.reason,
        )
        return _to_detail_dto(updated).model_dump(mode="json")

    return await run_idempotent(
        request=request,
        principal=principal,
        body_dict=payload.model_dump(mode="json"),
        status_code=200,
        handler=_exec,
    )


@router.post("/{decision_id}/trusted-confirmation", response_model=PaymentDecisionDetailOut)
async def submit_trusted_confirmation(
    request: Request,
    decision_id: UUID,
    payload: TrustedConfirmRequest,
    principal: Annotated[Principal, Depends(require(Permission.PAYMENTS_CUSTOMER))],
) -> Response:
    """Confirm or reject a payment awaiting trusted-person verification."""
    svc = get_scoring_service(request)
    actor = _actor(request, principal)

    async def _exec() -> dict[str, Any]:
        updated = await svc.trusted_confirmation(
            actor=actor,
            decision_id=decision_id,
            decision_choice=payload.decision,
            confirmer_mobile=payload.confirmer_mobile,
            reason=payload.reason,
        )
        return _to_detail_dto(updated).model_dump(mode="json")

    return await run_idempotent(
        request=request,
        principal=principal,
        body_dict=payload.model_dump(mode="json"),
        status_code=200,
        handler=_exec,
    )


@router.post("/{decision_id}/review", response_model=PaymentDecisionDetailOut)
async def review_payment(
    request: Request,
    decision_id: UUID,
    payload: PaymentReviewRequest,
    principal: Annotated[Principal, Depends(require(Permission.PAYMENTS_REVIEW))],
) -> Response:
    """Analyst decision (`RELEASE` or `DECLINE`) on a held payment under review."""
    svc = get_scoring_service(request)
    actor = _actor(request, principal)

    async def _exec() -> dict[str, Any]:
        updated = await svc.review_held_payment(
            actor=actor,
            decision_id=decision_id,
            decision_choice=payload.decision,
            reason=payload.reason,
        )
        return _to_detail_dto(updated).model_dump(mode="json")

    return await run_idempotent(
        request=request,
        principal=principal,
        body_dict=payload.model_dump(mode="json"),
        status_code=200,
        handler=_exec,
    )


@router.get("", response_model=PaymentDecisionListOut)
async def list_payments(
    request: Request,
    principal: Annotated[Principal, Depends(require(Permission.PAYMENTS_READ))],
    state: Annotated[PaymentState | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: Annotated[str | None, Query()] = None,
) -> PaymentDecisionListOut:
    """Keyset-paginated list of payment decisions for the authenticated tenant."""
    svc = get_scoring_service(request)
    page = await svc.list_decisions(
        tenant_id=principal.tenant_id,
        state=state,
        limit=limit,
        cursor=cursor,
    )
    return PaymentDecisionListOut(
        items=[_to_detail_dto(item) for item in page.items],
        next_cursor=page.next_cursor,
        has_more=page.has_more,
    )


@router.get("/{decision_id}", response_model=PaymentDecisionDetailOut)
async def get_payment(
    request: Request,
    decision_id: UUID,
    principal: Annotated[Principal, Depends(require(Permission.PAYMENTS_READ))],
) -> PaymentDecisionDetailOut:
    """Fetch a single payment decision and its chronological state timeline (`404` cross-tenant)."""
    svc = get_scoring_service(request)
    dec, events = await svc.get_decision_with_timeline(
        tenant_id=principal.tenant_id,
        decision_id=decision_id,
    )
    return _to_detail_dto(dec, events)
