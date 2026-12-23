"""Platform model registry admin endpoints."""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response

from prahari.api.idempotency import run_idempotent
from prahari.api.schemas.payments import CreateModelRequest, ModelOut
from prahari.api.security import require
from prahari.api.v1.deps_b6 import actor_from_principal, get_model_registry_service
from prahari.application.authz import authorize
from prahari.application.payments.admin_service import ModelRegistrationInput
from prahari.domain.authz import AuthzContext, AuthzResource, Permission, Principal
from prahari.ports.payments import ActorContext, ModelRecord
from prahari.settings import Settings

router = APIRouter(prefix="/v1/admin/models", tags=["admin-models"])


def _to_model_out(m: ModelRecord) -> ModelOut:
    return ModelOut(
        id=m.id,
        name=m.name,
        version=m.version,
        kind=m.kind,
        format=m.format,
        artifact_uri=m.artifact_uri,
        artifact_sha256=m.artifact_sha256,
        feature_schema_version=m.feature_schema_version,
        metrics=m.metrics,
        status=m.status,
        created_at=m.created_at,
        promoted_at=m.promoted_at,
    )


def _actor(request: Request, principal: Principal) -> ActorContext:
    actor_type, actor_id = actor_from_principal(principal)
    return ActorContext(
        tenant_id=principal.tenant_id,
        actor_type=actor_type,
        actor_id=actor_id,
        request_id=getattr(request.state, "request_id", None),
    )


@router.get("", response_model=list[ModelOut])
async def list_models(
    request: Request,
    principal: Annotated[Principal, Depends(require(Permission.ADMIN_MODELS))],  # noqa: ARG001
) -> list[ModelOut]:
    svc = get_model_registry_service(request)
    return [_to_model_out(m) for m in await svc.list_models()]


@router.post("", response_model=ModelOut, status_code=201)
async def register_model(
    request: Request,
    payload: CreateModelRequest,
    principal: Annotated[Principal, Depends(require(Permission.ADMIN_MODELS))],
) -> Response:
    settings: Settings = request.app.state.settings
    authorize(
        actor=principal,
        action="model.register",
        resource=AuthzResource(kind="MODEL"),
        context=AuthzContext(
            env=settings.ENV,
            require_privileged_mfa=settings.require_privileged_mfa,
            request_id=getattr(request.state, "request_id", None),
        ),
    )
    svc = get_model_registry_service(request)

    async def _exec() -> dict[str, Any]:
        rec = await svc.register_model(
            ModelRegistrationInput(
                name=payload.name,
                version=payload.version,
                kind=payload.kind,
                fmt=payload.format,
                artifact_uri=payload.artifact_uri,
                artifact_sha256=payload.artifact_sha256,
                feature_schema_version=payload.feature_schema_version,
                metrics=payload.metrics,
                status=payload.status,
            ),
            actor=_actor(request, principal),
        )
        return _to_model_out(rec).model_dump(mode="json")

    return await run_idempotent(
        request=request,
        principal=principal,
        body_dict=payload.model_dump(mode="json"),
        status_code=201,
        handler=_exec,
    )


@router.post("/{model_id}:promote", response_model=ModelOut)
async def promote_model(
    request: Request,
    model_id: UUID,
    principal: Annotated[Principal, Depends(require(Permission.ADMIN_MODELS))],
) -> Response:
    settings: Settings = request.app.state.settings
    authorize(
        actor=principal,
        action="model.promote",
        resource=AuthzResource(kind="MODEL", resource_id=str(model_id)),
        context=AuthzContext(
            env=settings.ENV,
            require_privileged_mfa=settings.require_privileged_mfa,
            request_id=getattr(request.state, "request_id", None),
        ),
    )
    svc = get_model_registry_service(request)

    async def _exec() -> dict[str, Any]:
        rec = await svc.promote_model(model_id=model_id, actor=_actor(request, principal))
        return _to_model_out(rec).model_dump(mode="json")

    return await run_idempotent(
        request=request,
        principal=principal,
        body_dict={},
        status_code=200,
        handler=_exec,
    )
