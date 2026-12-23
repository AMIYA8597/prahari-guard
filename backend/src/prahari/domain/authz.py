"""Pure RBAC permission model, role matrix, and principal definitions."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Literal
from uuid import UUID

from prahari.domain.enums import Role, TenantKind


class Permission(StrEnum):
    """Fine-grained route permissions matching Section S10.6."""

    ALERTS_READ = "alerts:read"
    CASES_READ = "cases:read"
    CASES_WRITE = "cases:write"
    CASES_ASSIGN = "cases:assign"
    PAYMENTS_READ = "payments:read"
    PAYMENTS_SCORE = "payments:score"
    PAYMENTS_OUTCOME = "payments:outcome"
    PAYMENTS_CUSTOMER = "payments:customer"
    PAYMENTS_REVIEW = "payments:review"
    CUSTOMERS_CONTROLS = "customers:controls"
    INGEST_WRITE = "ingest:write"
    HOLDS_READ = "holds:read"
    HOLDS_PROPOSE = "holds:propose"
    HOLDS_APPROVE = "holds:approve"
    HOLDS_RECORD = "holds:record"
    HOLDS_DECIDE = "holds:decide"
    GRAPH_READ = "graph:read"
    TRACES_READ = "traces:read"
    TRACES_ACT = "traces:act"
    COMPLAINTS_WRITE = "complaints:write"
    CONSORTIUM_SHARE = "consortium:share"
    CONSORTIUM_LOOKUP = "consortium:lookup"
    CONSORTIUM_OPERATE = "consortium:operate"
    INVESTIGATOR_READ_EVIDENCE = "investigator:read_evidence"
    INVESTIGATOR_WRITE_DRAFT = "investigator:write_draft"
    INVESTIGATOR_REVIEW_DRAFT = "investigator:review_draft"
    REPORTS_READ = "reports:read"
    REPORTS_EXPORT_STR = "reports:export_str"
    REPORTS_EXPORT_NCRP = "reports:export_ncrp"
    AUDIT_READ = "audit:read"
    ADMIN_USERS = "admin:users"
    ADMIN_API_CLIENTS = "admin:api_clients"
    ADMIN_POLICIES = "admin:policies"
    ADMIN_POLICIES_APPROVE = "admin:policies_approve"
    ADMIN_MODELS = "admin:models"
    ADMIN_RISK_FEEDS = "admin:risk_feeds"
    ADMIN_TENANTS = "admin:tenants"
    DEV_SCENARIOS = "dev:scenarios"


_READ_OPS = frozenset(
    {
        Permission.ALERTS_READ,
        Permission.CASES_READ,
        Permission.PAYMENTS_READ,
        Permission.HOLDS_READ,
        Permission.GRAPH_READ,
        Permission.TRACES_READ,
    }
)

ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.ANALYST: _READ_OPS
    | {
        Permission.CASES_WRITE,
        Permission.CASES_ASSIGN,
        Permission.PAYMENTS_REVIEW,
        Permission.HOLDS_PROPOSE,
        Permission.TRACES_ACT,
        Permission.COMPLAINTS_WRITE,
    },
    Role.NODAL_OFFICER: _READ_OPS
    | {
        Permission.CASES_WRITE,
        Permission.CASES_ASSIGN,
        Permission.PAYMENTS_REVIEW,
        Permission.HOLDS_PROPOSE,
        Permission.HOLDS_APPROVE,
        Permission.HOLDS_RECORD,
        Permission.HOLDS_DECIDE,
        Permission.TRACES_ACT,
        Permission.COMPLAINTS_WRITE,
        Permission.INVESTIGATOR_REVIEW_DRAFT,
        Permission.REPORTS_READ,
    },
    Role.COMPLIANCE_OFFICER: _READ_OPS
    | {
        Permission.CASES_WRITE,
        Permission.CASES_ASSIGN,
        Permission.HOLDS_PROPOSE,
        Permission.HOLDS_APPROVE,
        Permission.HOLDS_RECORD,
        Permission.HOLDS_DECIDE,
        Permission.INVESTIGATOR_REVIEW_DRAFT,
        Permission.REPORTS_READ,
        Permission.REPORTS_EXPORT_STR,
        Permission.REPORTS_EXPORT_NCRP,
        Permission.AUDIT_READ,
    },
    Role.BANK_ADMIN: _READ_OPS
    | {
        Permission.REPORTS_READ,
        Permission.AUDIT_READ,
        Permission.ADMIN_USERS,
        Permission.ADMIN_API_CLIENTS,
        Permission.ADMIN_POLICIES,
        Permission.ADMIN_POLICIES_APPROVE,
        Permission.ADMIN_MODELS,
    },
    Role.AUDITOR: _READ_OPS
    | {
        Permission.REPORTS_READ,
        Permission.AUDIT_READ,
    },
    Role.CONSORTIUM_OPERATOR: frozenset(
        {
            Permission.CONSORTIUM_OPERATE,
        }
    ),
    Role.PLATFORM_ADMIN: frozenset(
        {
            Permission.AUDIT_READ,
            Permission.ADMIN_USERS,
            Permission.ADMIN_API_CLIENTS,
            Permission.ADMIN_POLICIES,
            Permission.ADMIN_POLICIES_APPROVE,
            Permission.ADMIN_MODELS,
            Permission.ADMIN_RISK_FEEDS,
            Permission.ADMIN_TENANTS,
            Permission.CONSORTIUM_OPERATE,
        }
    ),
}

ALL_MACHINE_SCOPES: frozenset[str] = frozenset(p.value for p in Permission)


def permissions_for_roles(roles: frozenset[Role]) -> frozenset[Permission]:
    """Compute union of permissions granted by a set of roles."""
    perms: set[Permission] = set()
    for role in roles:
        perms.update(ROLE_PERMISSIONS.get(role, frozenset()))
    return frozenset(perms)


@dataclass(frozen=True)
class Principal:
    """Authenticated human user or machine API client bound to one tenant."""

    kind: Literal["USER", "API_CLIENT"]
    principal_id: str
    tenant_id: UUID
    tenant_code: str
    tenant_kind: TenantKind
    roles: frozenset[Role]
    permissions: frozenset[str]
    display_name: str
    user_id: UUID | None = None
    api_client_id: UUID | None = None
    aal: str | None = None
    token_jti: str | None = None
    token_iat: int | None = None
    token_exp: int | None = None

    def has_permission(self, permission: Permission | str, *, env: str = "prod") -> bool:
        perm_str = permission.value if isinstance(permission, Permission) else permission
        if perm_str == Permission.DEV_SCENARIOS.value:
            if env not in {"dev", "demo", "test"}:
                return False
            return Role.BANK_ADMIN in self.roles or Role.PLATFORM_ADMIN in self.roles
        return perm_str in self.permissions


PRIVILEGED_ROLES: frozenset[Role] = frozenset(
    {
        Role.NODAL_OFFICER,
        Role.COMPLIANCE_OFFICER,
        Role.BANK_ADMIN,
        Role.CONSORTIUM_OPERATOR,
        Role.PLATFORM_ADMIN,
    }
)

BANK_ASSIGNABLE_ROLES: frozenset[Role] = frozenset(
    {
        Role.ANALYST,
        Role.NODAL_OFFICER,
        Role.COMPLIANCE_OFFICER,
        Role.BANK_ADMIN,
        Role.AUDITOR,
    }
)

BANK_MACHINE_SCOPES: frozenset[str] = frozenset(
    {
        Permission.ALERTS_READ.value,
        Permission.CASES_READ.value,
        Permission.CASES_WRITE.value,
        Permission.CASES_ASSIGN.value,
        Permission.PAYMENTS_READ.value,
        Permission.PAYMENTS_SCORE.value,
        Permission.PAYMENTS_OUTCOME.value,
        Permission.PAYMENTS_CUSTOMER.value,
        Permission.PAYMENTS_REVIEW.value,
        Permission.CUSTOMERS_CONTROLS.value,
        Permission.INGEST_WRITE.value,
        Permission.HOLDS_READ.value,
        Permission.HOLDS_PROPOSE.value,
        Permission.HOLDS_RECORD.value,
        Permission.GRAPH_READ.value,
        Permission.TRACES_READ.value,
        Permission.TRACES_ACT.value,
        Permission.COMPLAINTS_WRITE.value,
        Permission.CONSORTIUM_SHARE.value,
        Permission.CONSORTIUM_LOOKUP.value,
        Permission.INVESTIGATOR_READ_EVIDENCE.value,
        Permission.INVESTIGATOR_WRITE_DRAFT.value,
        Permission.REPORTS_READ.value,
        Permission.REPORTS_EXPORT_NCRP.value,
        Permission.AUDIT_READ.value,
    }
)

CONSORTIUM_MACHINE_SCOPES: frozenset[str] = frozenset(
    {
        Permission.CONSORTIUM_OPERATE.value,
        Permission.CONSORTIUM_LOOKUP.value,
        Permission.CONSORTIUM_SHARE.value,
    }
)


def allowed_machine_scopes_for_issuer(principal: Principal) -> frozenset[str]:
    """Return the maximum set of machine client scopes an issuer may grant."""
    if principal.tenant_kind is TenantKind.PLATFORM and (
        Role.PLATFORM_ADMIN in principal.roles
        or (principal.kind == "API_CLIENT" and Permission.ADMIN_TENANTS.value in principal.permissions)
    ):
        return ALL_MACHINE_SCOPES
    if principal.tenant_kind is TenantKind.CONSORTIUM_HUB and (
        Role.CONSORTIUM_OPERATOR in principal.roles
        or (principal.kind == "API_CLIENT" and Permission.CONSORTIUM_OPERATE.value in principal.permissions)
    ):
        return CONSORTIUM_MACHINE_SCOPES
    if principal.tenant_kind is TenantKind.BANK and (
        Role.BANK_ADMIN in principal.roles
        or (principal.kind == "API_CLIENT" and Permission.ADMIN_API_CLIENTS.value in principal.permissions)
    ):
        return BANK_MACHINE_SCOPES
    return frozenset()


def allowed_roles_for_assignment(principal: Principal) -> frozenset[Role]:
    """Return the set of roles an administrator may assign within their tenant."""
    if principal.tenant_kind is TenantKind.PLATFORM and Role.PLATFORM_ADMIN in principal.roles:
        return frozenset(Role)
    if principal.tenant_kind is TenantKind.BANK and Role.BANK_ADMIN in principal.roles:
        return BANK_ASSIGNABLE_ROLES
    return frozenset()


def validate_machine_scopes(scopes: list[str]) -> list[str]:
    """Validate that all requested machine client scopes are known permissions."""
    unknown = [s for s in scopes if s not in ALL_MACHINE_SCOPES]
    if unknown:
        msg = f"Unknown API client scopes: {', '.join(unknown)}"
        raise ValueError(msg)
    return list(dict.fromkeys(scopes))


@dataclass(frozen=True, slots=True)
class AuthzResource:
    """Target resource metadata evaluated by the central authorization service."""

    kind: str
    tenant_id: UUID | None = None
    resource_id: str | None = None
    owner_user_id: UUID | None = None
    assignee_user_id: UUID | None = None
    created_by: str | None = None
    approved_by: str | None = None
    state: str | None = None
    restricted: bool = False
    target_role: Role | None = None
    target_user_id: UUID | None = None
    existing_target_roles: frozenset[Role] = field(default_factory=frozenset)
    requested_scopes: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class AuthzContext:
    """Execution environment & step-up metadata for authorization checks."""

    env: str = "prod"
    require_privileged_mfa: bool = False
    step_up_required: bool = False
    request_id: str | None = None


@dataclass(frozen=True, slots=True)
class AuthzDecision:
    """Outcome returned by pure authorization evaluation."""

    allowed: bool
    http_status: Literal[200, 403, 404]
    reason: str


_ACTION_REQUIRED_PERMISSION: dict[str, Permission] = {
    "alert.read": Permission.ALERTS_READ,
    "alert.dismiss": Permission.CASES_WRITE,
    "case.read": Permission.CASES_READ,
    "case.assign": Permission.CASES_ASSIGN,
    "case.write": Permission.CASES_WRITE,
    "hold.read": Permission.HOLDS_READ,
    "hold.propose": Permission.HOLDS_PROPOSE,
    "hold.approve": Permission.HOLDS_APPROVE,
    "hold.second_approve": Permission.HOLDS_APPROVE,
    "hold.reject": Permission.HOLDS_APPROVE,
    "hold.decide": Permission.HOLDS_DECIDE,
    "hold.record": Permission.HOLDS_RECORD,
    "policy.read": Permission.ADMIN_POLICIES,
    "policy.write": Permission.ADMIN_POLICIES,
    "policy.approve": Permission.ADMIN_POLICIES_APPROVE,
    "policy.activate": Permission.ADMIN_POLICIES_APPROVE,
    "model.read": Permission.ADMIN_MODELS,
    "model.register": Permission.ADMIN_MODELS,
    "model.promote": Permission.ADMIN_MODELS,
    "membership.list": Permission.ADMIN_USERS,
    "membership.upsert": Permission.ADMIN_USERS,
    "membership.revoke_sessions": Permission.ADMIN_USERS,
    "api_client.list": Permission.ADMIN_API_CLIENTS,
    "api_client.create": Permission.ADMIN_API_CLIENTS,
    "api_client.revoke": Permission.ADMIN_API_CLIENTS,
    "draft.review": Permission.INVESTIGATOR_REVIEW_DRAFT,
    "str.create": Permission.REPORTS_EXPORT_STR,
    "str.approve": Permission.REPORTS_EXPORT_STR,
    "str.export": Permission.REPORTS_EXPORT_STR,
    "evidence.upload": Permission.CASES_WRITE,
    "evidence.read": Permission.CASES_READ,
    "evidence.scan": Permission.ADMIN_USERS,
}


def _check_membership_upsert(actor: Principal, resource: AuthzResource) -> AuthzDecision | None:
    if resource.target_role is not None:
        allowed_roles = allowed_roles_for_assignment(actor)
        if resource.target_role not in allowed_roles:
            return AuthzDecision(
                False,
                403,
                f"Role {resource.target_role.value} cannot be assigned by {actor.tenant_kind.value} admin",
            )
    if (
        actor.user_id is not None
        and resource.target_user_id is not None
        and resource.target_user_id == actor.user_id
    ):
        return AuthzDecision(False, 403, "Administrators cannot modify their own role memberships")
    if resource.target_role in (Role.NODAL_OFFICER, Role.COMPLIANCE_OFFICER):
        other = Role.COMPLIANCE_OFFICER if resource.target_role is Role.NODAL_OFFICER else Role.NODAL_OFFICER
        if other in resource.existing_target_roles:
            return AuthzDecision(
                False,
                403,
                "Separation-of-duties: user cannot hold both NODAL_OFFICER and COMPLIANCE_OFFICER",
            )
    return None


def _check_creator_sod(actor: Principal, action: str, resource: AuthzResource) -> AuthzDecision | None:
    actor_user_str = str(actor.user_id) if actor.user_id is not None else None
    if (
        action == "draft.review"
        and resource.created_by is not None
        and (
            resource.created_by == actor.principal_id
            or (actor_user_str is not None and resource.created_by == f"user:{actor_user_str}")
        )
    ):
        return AuthzDecision(False, 403, "Maker-checker violation: creator cannot approve own AI draft")
    if (
        action == "policy.approve"
        and resource.created_by is not None
        and actor_user_str is not None
        and resource.created_by == actor_user_str
    ):
        return AuthzDecision(False, 403, "Maker-checker violation: policy creator cannot approve")
    if (
        action == "str.approve"
        and resource.created_by is not None
        and actor_user_str is not None
        and resource.created_by == actor_user_str
    ):
        return AuthzDecision(False, 403, "Maker-checker violation: STR creator cannot approve")
    if (
        action == "evidence.scan"
        and resource.created_by is not None
        and (
            resource.created_by == actor.principal_id
            or (actor_user_str is not None and resource.created_by == f"user:{actor_user_str}")
        )
    ):
        return AuthzDecision(False, 403, "Maker-checker violation: uploader cannot self-approve evidence")
    return None


def _check_sod_and_ownership(actor: Principal, action: str, resource: AuthzResource) -> AuthzDecision | None:
    if action in ("model.register", "model.promote") and (
        actor.tenant_kind is not TenantKind.PLATFORM or Role.PLATFORM_ADMIN not in actor.roles
    ):
        return AuthzDecision(
            False,
            403,
            "Global model registration and promotion require PLATFORM_ADMIN in PLATFORM tenant",
        )
    if action == "membership.upsert":
        return _check_membership_upsert(actor, resource)
    if action == "api_client.create" and resource.requested_scopes:
        allowed_scopes = allowed_machine_scopes_for_issuer(actor)
        disallowed = [s for s in resource.requested_scopes if s not in allowed_scopes]
        if disallowed:
            return AuthzDecision(
                False,
                403,
                f"Requested API client scopes exceed issuer authority: {', '.join(disallowed)}",
            )
    if action == "case.read" and resource.restricted:
        is_supervisor = bool(
            actor.roles & {Role.NODAL_OFFICER, Role.COMPLIANCE_OFFICER, Role.BANK_ADMIN, Role.AUDITOR}
        )
        if not is_supervisor and (actor.user_id is None or resource.assignee_user_id != actor.user_id):
            return AuthzDecision(False, 403, "Restricted case requires assignment or supervisory role")
    return _check_creator_sod(actor, action, resource)


def _check_action_permission(actor: Principal, action: str, ctx: AuthzContext) -> AuthzDecision | None:
    req_perm = _ACTION_REQUIRED_PERMISSION.get(action)
    if req_perm is None:
        # Fail closed: an action nobody mapped to a permission is a wiring bug, not an allow.
        return AuthzDecision(False, 403, f"Unknown action: {action}")
    if not actor.has_permission(req_perm, env=ctx.env):
        return AuthzDecision(False, 403, f"Missing required permission: {req_perm.value}")
    return None


def evaluate_authorization(
    *,
    actor: Principal,
    action: str,
    resource: AuthzResource | None = None,
    context: AuthzContext | None = None,
) -> AuthzDecision:
    """Pure RBAC/ABAC/SoD authorization evaluation across tenant, state, and MFA checks."""
    ctx = context or AuthzContext()
    denied_perm = _check_action_permission(actor, action, ctx)
    if denied_perm is not None:
        return denied_perm

    if (
        actor.kind == "USER"
        and (ctx.require_privileged_mfa or ctx.step_up_required)
        and (actor.roles & PRIVILEGED_ROLES or ctx.step_up_required)
        and actor.aal != "aal2"
    ):
        return AuthzDecision(False, 403, "MFA assurance level aal2 is required for privileged action")

    if resource is None:
        return AuthzDecision(True, 200, "allowed")

    if resource.tenant_id is not None and resource.tenant_id != actor.tenant_id:
        return AuthzDecision(False, 404, "Resource not found")

    denied = _check_sod_and_ownership(actor, action, resource)
    if denied is not None:
        return denied

    return AuthzDecision(True, 200, "allowed")
