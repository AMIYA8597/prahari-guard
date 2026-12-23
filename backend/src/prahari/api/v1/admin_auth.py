"""Identity, API client management, and membership admin endpoints."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response

from prahari.api.idempotency import run_idempotent
from prahari.api.schemas.admin import (
    ApiClientResponse,
    CreateApiClientRequest,
    CreateApiClientResponse,
    MembershipResponse,
    MeResponse,
    TenantMembershipOut,
    TenantSummaryOut,
    UpsertMembershipRequest,
)
from prahari.api.security import (
    CurrentPrincipal,
    get_auth_repo,
    get_clock,
    get_key_provider,
    get_token_revocation_store,
    require,
)
from prahari.application.admin_auth import IssueApiClientInput, issue_api_client
from prahari.application.authz import authorize
from prahari.core.errors import NotFoundError
from prahari.domain.authz import AuthzContext, AuthzResource, Permission, Principal
from prahari.ports.auth import ApiClientSummary, UpsertMembershipCmd
from prahari.settings import Settings

router = APIRouter(prefix="/v1", tags=["auth"])


def _to_client_dto(summary: ApiClientSummary) -> ApiClientResponse:
    return ApiClientResponse(
        id=summary.id,
        tenant_id=summary.tenant_id,
        name=summary.name,
        key_prefix=summary.key_prefix,
        scopes=list(summary.scopes),
        allowed_ips=list(summary.allowed_ips),
        status=summary.status,
        last_used_at=summary.last_used_at,
        created_by=summary.created_by,
        created_at=summary.created_at,
        revoked_at=summary.revoked_at,
    )


@router.get("/me", response_model=MeResponse)
async def get_me(principal: CurrentPrincipal) -> MeResponse:
    """Return authenticated principal identity, tenant context, roles, and permissions."""
    return MeResponse(
        principal_id=principal.principal_id,
        kind=principal.kind,
        tenant_id=principal.tenant_id,
        tenant_code=principal.tenant_code,
        tenant_kind=principal.tenant_kind,
        roles=sorted(principal.roles, key=lambda r: r.value),
        permissions=sorted(principal.permissions),
        display_name=principal.display_name,
        aal=principal.aal,
    )


@router.get("/me/tenants", response_model=list[TenantMembershipOut])
async def get_my_tenants(request: Request, principal: CurrentPrincipal) -> list[TenantMembershipOut]:
    """List tenants and assigned roles accessible to the authenticated principal."""
    if principal.user_id is None:
        return [
            TenantMembershipOut(
                tenant_id=principal.tenant_id,
                tenant_code=principal.tenant_code,
                tenant_kind=principal.tenant_kind,
                roles=sorted(principal.roles, key=lambda r: r.value),
                display_name=principal.display_name,
            )
        ]
    repo = get_auth_repo(request)
    rows = await repo.memberships_for_user(principal.user_id)
    grouped: dict[UUID, TenantMembershipOut] = {}
    for row in rows:
        existing = grouped.get(row.tenant_id)
        if existing is None:
            grouped[row.tenant_id] = TenantMembershipOut(
                tenant_id=row.tenant_id,
                tenant_code=row.tenant_code,
                tenant_kind=row.tenant_kind,
                roles=[row.role],
                display_name=row.display_name,
            )
        elif row.role not in existing.roles:
            existing.roles.append(row.role)
    return list(grouped.values())


@router.get("/admin/tenants", response_model=list[TenantSummaryOut])
async def list_admin_tenants(
    request: Request,
    principal: Annotated[Principal, Depends(require(Permission.ADMIN_USERS))],
) -> list[TenantSummaryOut]:
    """List synthetic tenant registry (all tenants for platform admin; own tenant for bank admin)."""
    repo = get_auth_repo(request)
    scope_id = None if Permission.ADMIN_TENANTS.value in principal.permissions else principal.tenant_id
    tenants = await repo.list_tenants(tenant_id=scope_id)
    return [
        TenantSummaryOut(
            id=t.id,
            code=t.code,
            name=t.name,
            kind=t.kind,
            bank_code=t.bank_code,
            demo_mode=t.demo_mode,
        )
        for t in tenants
    ]


@router.post("/admin/api-clients", response_model=CreateApiClientResponse, status_code=201)
async def create_api_client(
    request: Request,
    payload: CreateApiClientRequest,
    principal: Annotated[Principal, Depends(require(Permission.ADMIN_API_CLIENTS))],
) -> Response:
    """Issue a new signed API client for the principal's tenant (key shown once)."""
    settings: Settings = request.app.state.settings
    authorize(
        actor=principal,
        action="api_client.create",
        resource=AuthzResource(
            kind="API_CLIENT",
            tenant_id=principal.tenant_id,
            requested_scopes=tuple(payload.scopes),
        ),
        context=AuthzContext(
            env=settings.ENV,
            require_privileged_mfa=settings.require_privileged_mfa,
            request_id=getattr(request.state, "request_id", None),
        ),
    )
    repo = get_auth_repo(request)
    clock = get_clock(request)
    kp = get_key_provider(request)
    actor_uuid = principal.user_id or principal.api_client_id or principal.tenant_id

    async def _execute() -> dict[str, object]:
        issued = await issue_api_client(
            repo=repo,
            settings=settings,
            clock=clock,
            key_provider=kp,
            params=IssueApiClientInput(
                tenant_id=principal.tenant_id,
                name=payload.name,
                scopes=payload.scopes,
                allowed_ips=payload.allowed_ips,
                created_by=actor_uuid,
                environment=payload.environment,
            ),
        )
        dto = CreateApiClientResponse(
            client=_to_client_dto(issued.summary),
            api_key=issued.api_key,
            signing_secret_b64=issued.signing_secret_b64,
        )
        return dto.model_dump(mode="json")

    return await run_idempotent(
        request=request,
        principal=principal,
        body_dict=payload.model_dump(mode="json"),
        status_code=201,
        handler=_execute,
    )


@router.get("/admin/api-clients", response_model=list[ApiClientResponse])
async def list_api_clients(
    request: Request,
    principal: Annotated[Principal, Depends(require(Permission.ADMIN_API_CLIENTS))],
) -> list[ApiClientResponse]:
    """List API clients belonging to the principal's tenant."""
    repo = get_auth_repo(request)
    items = await repo.list_api_clients(principal.tenant_id)
    return [_to_client_dto(item) for item in items]


@router.post("/admin/api-clients/{client_id}:revoke", response_model=ApiClientResponse)
async def revoke_api_client(
    request: Request,
    client_id: UUID,
    principal: Annotated[Principal, Depends(require(Permission.ADMIN_API_CLIENTS))],
) -> Response:
    """Revoke an API client belonging to the principal's tenant (404 across tenants)."""
    repo = get_auth_repo(request)
    clock = get_clock(request)

    async def _execute() -> dict[str, object]:
        revoked = await repo.revoke_api_client(
            tenant_id=principal.tenant_id,
            client_id=client_id,
            revoked_at=clock.now(),
            revoked_by=principal.principal_id,
        )
        if revoked is None:
            msg = "API client not found"
            raise NotFoundError(msg)
        return _to_client_dto(revoked).model_dump(mode="json")

    return await run_idempotent(
        request=request,
        principal=principal,
        body_dict={"client_id": str(client_id)},
        status_code=200,
        handler=_execute,
    )


@router.get("/admin/memberships", response_model=list[MembershipResponse])
async def list_memberships(
    request: Request,
    principal: Annotated[Principal, Depends(require(Permission.ADMIN_USERS))],
) -> list[MembershipResponse]:
    """List role memberships within the principal's tenant."""
    repo = get_auth_repo(request)
    rows = await repo.list_memberships(principal.tenant_id)
    return [
        MembershipResponse(user_id=uid, role=role, display_name=name, active=active)
        for uid, role, name, active in rows
    ]


@router.post("/admin/memberships", response_model=MembershipResponse, status_code=201)
async def upsert_membership(
    request: Request,
    payload: UpsertMembershipRequest,
    principal: Annotated[Principal, Depends(require(Permission.ADMIN_USERS))],
) -> Response:
    """Assign or update a Supabase Auth user's role in the principal's tenant."""
    settings: Settings = request.app.state.settings
    repo = get_auth_repo(request)
    clock = get_clock(request)
    existing_rows = await repo.list_memberships(principal.tenant_id)
    existing_target_roles = frozenset(
        role for uid, role, _name, active in existing_rows if uid == payload.user_id and active
    )
    authorize(
        actor=principal,
        action="membership.upsert",
        resource=AuthzResource(
            kind="MEMBERSHIP",
            tenant_id=principal.tenant_id,
            target_role=payload.role,
            target_user_id=payload.user_id,
            existing_target_roles=existing_target_roles,
        ),
        context=AuthzContext(
            env=settings.ENV,
            require_privileged_mfa=settings.require_privileged_mfa,
            request_id=getattr(request.state, "request_id", None),
        ),
    )

    async def _execute() -> dict[str, object]:
        await repo.upsert_membership(
            UpsertMembershipCmd(
                tenant_id=principal.tenant_id,
                user_id=payload.user_id,
                role=payload.role,
                display_name=payload.display_name,
                active=payload.active,
                created_at=clock.now(),
                changed_by=principal.principal_id,
            )
        )
        dto = MembershipResponse(
            user_id=payload.user_id,
            role=payload.role,
            display_name=payload.display_name,
            active=payload.active,
        )
        return dto.model_dump(mode="json")

    return await run_idempotent(
        request=request,
        principal=principal,
        body_dict=payload.model_dump(mode="json"),
        status_code=201,
        handler=_execute,
    )


@router.post("/auth/logout")
async def logout_current_session(request: Request, principal: CurrentPrincipal) -> dict[str, bool]:
    """Revoke the caller's current JWT until its expiry timestamp."""
    if principal.kind == "USER" and principal.token_jti is not None:
        clock = get_clock(request)
        store = get_token_revocation_store(request)
        exp_ts = (
            float(principal.token_exp)
            if principal.token_exp is not None
            else clock.now().timestamp() + 3600.0
        )
        await store.revoke_token(principal.token_jti, exp_ts)
    return {"revoked": True}


@router.post("/admin/users/{user_id}:revoke-sessions")
async def revoke_user_sessions(
    request: Request,
    user_id: UUID,
    principal: Annotated[Principal, Depends(require(Permission.ADMIN_USERS))],
) -> dict[str, str]:
    """Revoke all active JWT sessions for a member of the principal's tenant (404 cross-tenant)."""
    settings: Settings = request.app.state.settings
    authorize(
        actor=principal,
        action="membership.revoke_sessions",
        resource=AuthzResource(
            kind="USER",
            tenant_id=principal.tenant_id,
            target_user_id=user_id,
        ),
        context=AuthzContext(
            env=settings.ENV,
            require_privileged_mfa=settings.require_privileged_mfa,
            request_id=getattr(request.state, "request_id", None),
        ),
    )
    repo = get_auth_repo(request)
    members = await repo.list_memberships(principal.tenant_id)
    if not any(uid == user_id for uid, _r, _n, _a in members):
        msg = "User membership not found in tenant"
        raise NotFoundError(msg)
    clock = get_clock(request)
    store = get_token_revocation_store(request)
    await store.revoke_user_sessions(user_id, clock.now().timestamp())
    return {"status": "revoked", "user_id": str(user_id)}
