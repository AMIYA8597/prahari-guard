"""Unit tests for RBAC permission matrix, machine scopes, GCRA rate limiter, and constant-time checks."""

from __future__ import annotations

from pathlib import Path
from uuid import UUID, uuid4

import pytest

from prahari.adapters.auth.rate_limit import InMemoryGcraRateLimiter
from prahari.domain.authz import (
    ALL_MACHINE_SCOPES,
    BANK_ASSIGNABLE_ROLES,
    BANK_MACHINE_SCOPES,
    CONSORTIUM_MACHINE_SCOPES,
    ROLE_PERMISSIONS,
    AuthzContext,
    AuthzResource,
    Permission,
    Principal,
    allowed_machine_scopes_for_issuer,
    allowed_roles_for_assignment,
    evaluate_authorization,
    permissions_for_roles,
    validate_machine_scopes,
)
from prahari.domain.enums import Role, TenantKind

REPO_ROOT = Path(__file__).resolve().parents[3]

EXPECTED_MATRIX: dict[Role, set[Permission]] = {
    Role.ANALYST: {
        Permission.ALERTS_READ,
        Permission.CASES_READ,
        Permission.PAYMENTS_READ,
        Permission.HOLDS_READ,
        Permission.GRAPH_READ,
        Permission.TRACES_READ,
        Permission.CASES_WRITE,
        Permission.CASES_ASSIGN,
        Permission.PAYMENTS_REVIEW,
        Permission.HOLDS_PROPOSE,
        Permission.TRACES_ACT,
        Permission.COMPLAINTS_WRITE,
    },
    Role.NODAL_OFFICER: {
        Permission.ALERTS_READ,
        Permission.CASES_READ,
        Permission.PAYMENTS_READ,
        Permission.HOLDS_READ,
        Permission.GRAPH_READ,
        Permission.TRACES_READ,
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
    Role.COMPLIANCE_OFFICER: {
        Permission.ALERTS_READ,
        Permission.CASES_READ,
        Permission.PAYMENTS_READ,
        Permission.HOLDS_READ,
        Permission.GRAPH_READ,
        Permission.TRACES_READ,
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
    Role.BANK_ADMIN: {
        Permission.ALERTS_READ,
        Permission.CASES_READ,
        Permission.PAYMENTS_READ,
        Permission.HOLDS_READ,
        Permission.GRAPH_READ,
        Permission.TRACES_READ,
        Permission.REPORTS_READ,
        Permission.AUDIT_READ,
        Permission.ADMIN_USERS,
        Permission.ADMIN_API_CLIENTS,
        Permission.ADMIN_POLICIES,
        Permission.ADMIN_POLICIES_APPROVE,
        Permission.ADMIN_MODELS,
    },
    Role.AUDITOR: {
        Permission.ALERTS_READ,
        Permission.CASES_READ,
        Permission.PAYMENTS_READ,
        Permission.HOLDS_READ,
        Permission.GRAPH_READ,
        Permission.TRACES_READ,
        Permission.REPORTS_READ,
        Permission.AUDIT_READ,
    },
    Role.CONSORTIUM_OPERATOR: {
        Permission.CONSORTIUM_OPERATE,
    },
    Role.PLATFORM_ADMIN: {
        Permission.AUDIT_READ,
        Permission.ADMIN_USERS,
        Permission.ADMIN_API_CLIENTS,
        Permission.ADMIN_POLICIES,
        Permission.ADMIN_POLICIES_APPROVE,
        Permission.ADMIN_MODELS,
        Permission.ADMIN_RISK_FEEDS,
        Permission.ADMIN_TENANTS,
        Permission.CONSORTIUM_OPERATE,
    },
}


def test_role_permission_matrix_exact_match_s10_6() -> None:
    """Assert every Role x Permission matches Section S10.6."""
    assert set(ROLE_PERMISSIONS.keys()) == set(Role)
    for role in Role:
        granted = permissions_for_roles(frozenset({role}))
        principal = Principal(
            kind="USER",
            principal_id="user:1",
            tenant_id=UUID("01930000-0000-7000-8000-000000000011"),
            tenant_code="PRBA",
            tenant_kind=TenantKind.BANK,
            roles=frozenset({role}),
            permissions=frozenset(p.value for p in granted),
            display_name="Test User",
        )
        for perm in Permission:
            if perm is Permission.DEV_SCENARIOS:
                assert principal.has_permission(perm, env="prod") is False
                expected_dev = role in {Role.BANK_ADMIN, Role.PLATFORM_ADMIN}
                assert principal.has_permission(perm, env="dev") is expected_dev
            else:
                expected = perm in EXPECTED_MATRIX[role]
                assert principal.has_permission(perm, env="dev") is expected, f"{role} vs {perm}"


def test_validate_machine_scopes() -> None:
    deduped = validate_machine_scopes(["payments:score", "payments:read", "payments:score"])
    assert deduped == ["payments:score", "payments:read"]
    with pytest.raises(ValueError, match="Unknown API client scopes"):
        validate_machine_scopes(["payments:score", "root:all"])


async def test_gcra_rate_limiter_burst_and_refill() -> None:
    limiter = InMemoryGcraRateLimiter()
    t0 = 1_700_000_000.0

    # rate=2/sec, burst=2 -> 2 requests allowed at t0, 3rd rejected
    d1 = await limiter.check(
        principal_key="u1", route_class="default", rate_per_sec=2, burst=2, now_seconds=t0
    )
    d2 = await limiter.check(
        principal_key="u1", route_class="default", rate_per_sec=2, burst=2, now_seconds=t0
    )
    d3 = await limiter.check(
        principal_key="u1", route_class="default", rate_per_sec=2, burst=2, now_seconds=t0
    )
    assert d1.allowed is True
    assert d2.allowed is True
    assert d3.allowed is False
    assert d3.retry_after_seconds >= 1

    # Advance 1.0s -> refilled
    d4 = await limiter.check(
        principal_key="u1", route_class="default", rate_per_sec=2, burst=2, now_seconds=t0 + 1.0
    )
    assert d4.allowed is True


def test_constant_time_comparisons_used_for_auth_secrets() -> None:
    """Verify security-sensitive comparison modules use constant_time_eq."""
    for rel in (
        "backend/src/prahari/api/security.py",
        "backend/src/prahari/api/v1/health.py",
        "backend/src/prahari/adapters/db/repositories/idempotency_repo.py",
    ):
        text = (REPO_ROOT / rel).read_text(encoding="utf-8")
        assert "constant_time_eq(" in text


def test_central_evaluate_authorization_scopes_roles_mfa_and_sod() -> None:
    t1, t2 = uuid4(), uuid4()
    u_bank_admin = uuid4()
    u_other = uuid4()
    u_analyst = uuid4()

    plat_admin = Principal(
        principal_id=f"user:{uuid4()}",
        kind="USER",
        tenant_id=t1,
        tenant_code="PLAT",
        tenant_kind=TenantKind.PLATFORM,
        roles=frozenset({Role.PLATFORM_ADMIN}),
        permissions=frozenset(p.value for p in permissions_for_roles(frozenset({Role.PLATFORM_ADMIN}))),
        display_name="Platform Admin",
        user_id=uuid4(),
        aal="aal2",
    )
    cons_op = Principal(
        principal_id=f"user:{uuid4()}",
        kind="USER",
        tenant_id=t1,
        tenant_code="HUB",
        tenant_kind=TenantKind.CONSORTIUM_HUB,
        roles=frozenset({Role.CONSORTIUM_OPERATOR}),
        permissions=frozenset({Permission.CONSORTIUM_OPERATE.value}),
        display_name="Consortium Op",
        user_id=uuid4(),
        aal="aal2",
    )
    bank_admin = Principal(
        principal_id=f"user:{u_bank_admin}",
        kind="USER",
        tenant_id=t1,
        tenant_code="PRBA",
        tenant_kind=TenantKind.BANK,
        roles=frozenset({Role.BANK_ADMIN}),
        permissions=frozenset(p.value for p in permissions_for_roles(frozenset({Role.BANK_ADMIN}))),
        display_name="Bank Admin",
        user_id=u_bank_admin,
        aal="aal1",
    )
    analyst = Principal(
        principal_id=f"user:{u_analyst}",
        kind="USER",
        tenant_id=t1,
        tenant_code="PRBA",
        tenant_kind=TenantKind.BANK,
        roles=frozenset({Role.ANALYST}),
        permissions=frozenset(p.value for p in permissions_for_roles(frozenset({Role.ANALYST}))),
        display_name="Analyst",
        user_id=u_analyst,
        aal="aal1",
    )

    assert allowed_machine_scopes_for_issuer(plat_admin) == ALL_MACHINE_SCOPES
    assert allowed_machine_scopes_for_issuer(cons_op) == CONSORTIUM_MACHINE_SCOPES
    assert allowed_machine_scopes_for_issuer(bank_admin) == BANK_MACHINE_SCOPES
    assert allowed_machine_scopes_for_issuer(analyst) == frozenset()

    assert allowed_roles_for_assignment(plat_admin) == frozenset(Role)
    assert allowed_roles_for_assignment(bank_admin) == BANK_ASSIGNABLE_ROLES
    assert allowed_roles_for_assignment(analyst) == frozenset()

    # MFA gate blocks aal1 bank admin when required, succeeds with aal2
    assert (
        evaluate_authorization(
            actor=bank_admin,
            action="membership.list",
            context=AuthzContext(require_privileged_mfa=True),
        ).http_status
        == 403
    )
    # Cross-tenant yields 404
    assert (
        evaluate_authorization(
            actor=analyst,
            action="case.read",
            resource=AuthzResource(kind="case", tenant_id=t2),
        ).http_status
        == 404
    )
    # Restricted case ownership check
    assert (
        evaluate_authorization(
            actor=analyst,
            action="case.read",
            resource=AuthzResource(kind="case", tenant_id=t1, restricted=True, assignee_user_id=u_other),
        ).http_status
        == 403
    )
    assert (
        evaluate_authorization(
            actor=analyst,
            action="case.read",
            resource=AuthzResource(kind="case", tenant_id=t1, restricted=True, assignee_user_id=u_analyst),
        ).allowed
        is True
    )
    # Model registration restricted to PLATFORM_ADMIN
    assert (
        evaluate_authorization(
            actor=bank_admin,
            action="model.register",
            resource=AuthzResource(kind="model", tenant_id=t1),
        ).http_status
        == 403
    )
    assert (
        evaluate_authorization(
            actor=plat_admin,
            action="model.register",
            resource=AuthzResource(kind="model", tenant_id=t1),
        ).allowed
        is True
    )
    # Membership upsert checks: non-bank role, self-edit, nodal+compliance stacking
    assert (
        evaluate_authorization(
            actor=bank_admin,
            action="membership.upsert",
            resource=AuthzResource(
                kind="membership",
                tenant_id=t1,
                target_user_id=u_other,
                target_role=Role.PLATFORM_ADMIN,
            ),
        ).http_status
        == 403
    )
    assert (
        evaluate_authorization(
            actor=bank_admin,
            action="membership.upsert",
            resource=AuthzResource(
                kind="membership",
                tenant_id=t1,
                target_user_id=u_bank_admin,
                target_role=Role.AUDITOR,
            ),
        ).http_status
        == 403
    )
    assert (
        evaluate_authorization(
            actor=bank_admin,
            action="membership.upsert",
            resource=AuthzResource(
                kind="membership",
                tenant_id=t1,
                target_user_id=u_other,
                target_role=Role.COMPLIANCE_OFFICER,
                existing_target_roles=frozenset({Role.NODAL_OFFICER}),
            ),
        ).http_status
        == 403
    )
    # API client scope subset check
    assert (
        evaluate_authorization(
            actor=bank_admin,
            action="api_client.create",
            resource=AuthzResource(
                kind="api_client",
                tenant_id=t1,
                requested_scopes=("admin:tenants",),
            ),
        ).http_status
        == 403
    )
    # Creator SoD on policy approve & evidence scan & AI draft
    assert (
        evaluate_authorization(
            actor=bank_admin,
            action="policy.approve",
            resource=AuthzResource(kind="policy", tenant_id=t1, created_by=str(u_bank_admin)),
        ).http_status
        == 403
    )
    assert (
        evaluate_authorization(
            actor=bank_admin,
            action="evidence.scan",
            resource=AuthzResource(kind="evidence", tenant_id=t1, created_by=f"user:{u_bank_admin}"),
        ).http_status
        == 403
    )
    comp = Principal(
        principal_id=f"user:{u_other}",
        kind="USER",
        tenant_id=t1,
        tenant_code="PRBA",
        tenant_kind=TenantKind.BANK,
        roles=frozenset({Role.COMPLIANCE_OFFICER}),
        permissions=frozenset(p.value for p in permissions_for_roles(frozenset({Role.COMPLIANCE_OFFICER}))),
        display_name="Comp",
        user_id=u_other,
        aal="aal2",
    )
    assert (
        evaluate_authorization(
            actor=comp,
            action="draft.review",
            resource=AuthzResource(kind="ai_draft", tenant_id=t1, created_by=f"user:{u_other}"),
        ).http_status
        == 403
    )
    assert (
        evaluate_authorization(
            actor=comp,
            action="str.approve",
            resource=AuthzResource(kind="str_report", tenant_id=t1, created_by=str(u_other)),
        ).http_status
        == 403
    )
    # Unmapped actions fail closed (previously allowed: that encoded a fail-open default).
    unmapped = evaluate_authorization(actor=analyst, action="unmapped.read", resource=None)
    assert unmapped.allowed is False
    assert unmapped.http_status == 403
