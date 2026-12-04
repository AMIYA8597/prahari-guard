"""Pure RBAC permission model, role matrix, and principal definitions."""

from __future__ import annotations

from dataclasses import dataclass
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

    def has_permission(self, permission: Permission | str, *, env: str = "prod") -> bool:
        perm_str = permission.value if isinstance(permission, Permission) else permission
        if perm_str == Permission.DEV_SCENARIOS.value:
            if env not in {"dev", "demo", "test"}:
                return False
            return Role.BANK_ADMIN in self.roles or Role.PLATFORM_ADMIN in self.roles
        return perm_str in self.permissions


def validate_machine_scopes(scopes: list[str]) -> list[str]:
    """Validate that all requested machine client scopes are known permissions."""
    unknown = [s for s in scopes if s not in ALL_MACHINE_SCOPES]
    if unknown:
        msg = f"Unknown API client scopes: {', '.join(unknown)}"
        raise ValueError(msg)
    return list(dict.fromkeys(scopes))
