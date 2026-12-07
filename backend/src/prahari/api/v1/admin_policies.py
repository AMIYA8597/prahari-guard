"""Policy DSL management and maker-checker approval endpoints."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response

from prahari.api.idempotency import run_idempotent
from prahari.api.schemas.payments import PolicyOut, PolicyUpsertRequest
from prahari.api.security import require
from prahari.api.v1.deps_b6 import get_policy_admin_service
from prahari.domain.authz import Permission, Principal
from prahari.ports.payments import PolicyRecord

router = APIRouter(prefix="/v1/admin/policies", tags=["admin-policies"])


def _to_policy_out(pol: PolicyRecord) -> PolicyOut:
    return PolicyOut(
        version=pol.version,
        content=pol.content,
        content_hash=pol.content_hash,
        status=pol.status,
        simulation=pol.simulation,
        created_by=pol.created_by,
        approved_by=pol.approved_by,
        created_at=pol.created_at,
        activated_at=pol.activated_at,
    )


@router.get("", response_model=list[PolicyOut])
async def list_policies(
    request: Request,
    principal: Annotated[Principal, Depends(require(Permission.ADMIN_POLICIES))],
) -> list[PolicyOut]:
    svc = get_policy_admin_service(request)
    return [_to_policy_out(p) for p in await svc.list_policies(tenant_id=principal.tenant_id)]


@router.post("", response_model=PolicyOut, status_code=201)
async def create_policy_draft(
    request: Request,
    payload: PolicyUpsertRequest,
    principal: Annotated[Principal, Depends(require(Permission.ADMIN_POLICIES))],
) -> Response:
    svc = get_policy_admin_service(request)
    actor_uuid = principal.user_id or principal.api_client_id or principal.tenant_id

    async def _exec() -> dict[str, Any]:
        pol = await svc.create_or_update_draft(
            tenant_id=principal.tenant_id,
            content=payload.content,
            actor_user_id=actor_uuid,
        )
        return _to_policy_out(pol).model_dump(mode="json")

    return await run_idempotent(
        request=request,
        principal=principal,
        body_dict=payload.model_dump(mode="json"),
        status_code=201,
        handler=_exec,
    )


@router.put("/{version}", response_model=PolicyOut)
async def update_policy_draft(
    request: Request,
    version: str,
    payload: PolicyUpsertRequest,
    principal: Annotated[Principal, Depends(require(Permission.ADMIN_POLICIES))],
) -> Response:
    svc = get_policy_admin_service(request)
    actor_uuid = principal.user_id or principal.api_client_id or principal.tenant_id

    async def _exec() -> dict[str, Any]:
        pol = await svc.create_or_update_draft(
            tenant_id=principal.tenant_id,
            content=payload.content,
            actor_user_id=actor_uuid,
            expected_version=version,
        )
        return _to_policy_out(pol).model_dump(mode="json")

    return await run_idempotent(
        request=request,
        principal=principal,
        body_dict=payload.model_dump(mode="json"),
        status_code=200,
        handler=_exec,
    )


@router.post("/{version}:simulate", response_model=PolicyOut)
async def simulate_policy(
    request: Request,
    version: str,
    principal: Annotated[Principal, Depends(require(Permission.ADMIN_POLICIES))],
) -> Response:
    svc = get_policy_admin_service(request)

    async def _exec() -> dict[str, Any]:
        pol = await svc.simulate_policy(tenant_id=principal.tenant_id, version=version)
        return _to_policy_out(pol).model_dump(mode="json")

    return await run_idempotent(
        request=request,
        principal=principal,
        body_dict={},
        status_code=200,
        handler=_exec,
    )


@router.post("/{version}:approve", response_model=PolicyOut)
async def approve_policy(
    request: Request,
    version: str,
    principal: Annotated[
        Principal,
        Depends(require(Permission.ADMIN_POLICIES, Permission.ADMIN_POLICIES_APPROVE)),
    ],
) -> Response:
    svc = get_policy_admin_service(request)
    actor_uuid = principal.user_id or principal.api_client_id or principal.tenant_id

    async def _exec() -> dict[str, Any]:
        pol = await svc.approve_policy(
            tenant_id=principal.tenant_id,
            version=version,
            approver_id=actor_uuid,
        )
        return _to_policy_out(pol).model_dump(mode="json")

    return await run_idempotent(
        request=request,
        principal=principal,
        body_dict={},
        status_code=200,
        handler=_exec,
    )


@router.post("/{version}:activate", response_model=PolicyOut)
async def activate_policy(
    request: Request,
    version: str,
    principal: Annotated[
        Principal,
        Depends(require(Permission.ADMIN_POLICIES, Permission.ADMIN_POLICIES_APPROVE)),
    ],
) -> Response:
    svc = get_policy_admin_service(request)
    actor_uuid = principal.user_id or principal.api_client_id or principal.tenant_id

    async def _exec() -> dict[str, Any]:
        pol = await svc.activate_policy(
            tenant_id=principal.tenant_id,
            version=version,
            activator_id=actor_uuid,
        )
        return _to_policy_out(pol).model_dump(mode="json")

    return await run_idempotent(
        request=request,
        principal=principal,
        body_dict={},
        status_code=200,
        handler=_exec,
    )


@router.post("/{version}:shadow", response_model=PolicyOut)
async def shadow_policy(
    request: Request,
    version: str,
    principal: Annotated[Principal, Depends(require(Permission.ADMIN_POLICIES))],
) -> Response:
    svc = get_policy_admin_service(request)

    async def _exec() -> dict[str, Any]:
        pol = await svc.shadow_policy(tenant_id=principal.tenant_id, version=version)
        return _to_policy_out(pol).model_dump(mode="json")

    return await run_idempotent(
        request=request,
        principal=principal,
        body_dict={},
        status_code=200,
        handler=_exec,
    )
