"""Unit tests for RBAC permission matrix, machine scopes, GCRA rate limiter, and constant-time checks."""

from __future__ import annotations

from pathlib import Path
from uuid import UUID

import pytest

from prahari.adapters.auth.rate_limit import InMemoryGcraRateLimiter
from prahari.domain.authz import (
    ROLE_PERMISSIONS,
    Permission,
    Principal,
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
