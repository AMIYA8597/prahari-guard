"""Customer self-protection control endpoints (kill switch, trusted contact, payee whitelist)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response

from prahari.api.idempotency import run_idempotent
from prahari.api.schemas.bounded import CustomerRef
from prahari.api.schemas.payments import (
    KillSwitchRequest,
    TrustedContactOut,
    TrustedContactRequest,
    WhitelistPayeeOut,
    WhitelistPayeeRequest,
)
from prahari.api.security import require
from prahari.api.v1.deps_b6 import actor_from_principal, get_controls_service
from prahari.domain.authz import Permission, Principal
from prahari.ports.payments import ActorContext

router = APIRouter(prefix="/v1/customers", tags=["customers"])


def _actor(request: Request, principal: Principal) -> ActorContext:
    actor_type, actor_id = actor_from_principal(principal)
    return ActorContext(
        tenant_id=principal.tenant_id,
        actor_type=actor_type,
        actor_id=actor_id,
        request_id=getattr(request.state, "request_id", None),
    )


@router.put("/{customer_ref}/controls")
async def update_customer_controls(
    request: Request,
    customer_ref: CustomerRef,
    payload: KillSwitchRequest,
    principal: Annotated[Principal, Depends(require(Permission.CUSTOMERS_CONTROLS))],
) -> dict[str, Any]:
    """Toggle customer digital payment kill switch."""
    svc = get_controls_service(request)
    return await svc.set_kill_switch(
        actor=_actor(request, principal),
        customer_ref=customer_ref,
        kill_switch_on=payload.kill_switch_on,
    )


@router.put("/{customer_ref}/trusted-contact", response_model=TrustedContactOut)
async def set_trusted_contact(
    request: Request,
    customer_ref: CustomerRef,
    payload: TrustedContactRequest,
    principal: Annotated[Principal, Depends(require(Permission.CUSTOMERS_CONTROLS))],
) -> TrustedContactOut:
    """Enroll or replace a customer's trusted contact (effective after 24h cooling period)."""
    svc = get_controls_service(request)
    tc_id, set_at, effective_from = await svc.set_trusted_contact(
        actor=_actor(request, principal),
        customer_ref=customer_ref,
        name=payload.name,
        mobile=payload.mobile,
    )
    return TrustedContactOut(trusted_contact_id=tc_id, set_at=set_at, effective_from=effective_from)


@router.delete("/{customer_ref}/trusted-contact")
async def revoke_trusted_contact(
    request: Request,
    customer_ref: CustomerRef,
    principal: Annotated[Principal, Depends(require(Permission.CUSTOMERS_CONTROLS))],
) -> dict[str, bool]:
    """Revoke the customer's active trusted contact immediately."""
    svc = get_controls_service(request)
    revoked = await svc.revoke_trusted_contact(
        actor=_actor(request, principal),
        customer_ref=customer_ref,
    )
    return {"revoked": revoked}


@router.post("/{customer_ref}/payees/whitelist", response_model=WhitelistPayeeOut)
async def whitelist_payee(
    request: Request,
    customer_ref: CustomerRef,
    payload: WhitelistPayeeRequest,
    principal: Annotated[Principal, Depends(require(Permission.CUSTOMERS_CONTROLS))],
) -> Response:
    """Whitelist a payee identifier with 24h cooling period."""
    svc = get_controls_service(request)
    actor = _actor(request, principal)

    async def _exec() -> dict[str, Any]:
        wt, eff = await svc.whitelist_payee(
            actor=actor,
            customer_ref=customer_ref,
            payer_account_ref=payload.payer_account_ref,
            payee_identifier=payload.payee_identifier,
        )
        return WhitelistPayeeOut(whitelisted_at=wt, whitelist_effective_at=eff).model_dump(mode="json")

    return await run_idempotent(
        request=request,
        principal=principal,
        body_dict=payload.model_dump(mode="json"),
        status_code=200,
        handler=_exec,
    )
