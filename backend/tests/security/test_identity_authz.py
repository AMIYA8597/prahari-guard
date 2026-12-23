"""Milestone 1 security tests: identity, MFA aal2, revocation, central authz, SoD & privilege escalation."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from uuid import UUID, uuid4

import jwt as pyjwt
import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr

from prahari.adapters.auth.rate_limit import InMemoryGcraRateLimiter
from prahari.application.authz import authorize
from prahari.core.clock import MutableClock
from prahari.core.errors import ForbiddenError, NotFoundError
from prahari.domain.authz import AuthzContext, AuthzResource, Permission, Principal
from prahari.domain.enums import ActorType, PolicyStatus, Role, TenantKind
from prahari.main import create_app
from prahari.ports.payments import ActorContext, PolicyRecord
from tests.conftest import make_test_settings
from tests.factories.auth_fakes import FakeAuthRepository, FakeIdempotencyStore, FakeNonceStore
from tests.factories.cases_fakes import InMemoryCasesRepository
from tests.factories.investigator_fakes import InMemoryInvestigatorRepository
from tests.factories.payments_fakes import InMemoryPaymentsRepository

_HS_SECRET = "m1-sec-test-hs256-secret-32-bytes!!"  # noqa: S105  # pragma: allowlist secret
BASE_NOW = datetime(2026, 12, 5, 12, 0, 0, tzinfo=UTC)


def _mint_hs_jwt(
    sub: UUID,
    iss: str,
    now: datetime,
    *,
    aal: str | None = None,
    jti: str | None = None,
) -> str:
    payload: dict[str, object] = {
        "sub": str(sub),
        "iss": iss,
        "aud": "authenticated",
        "iat": int(now.timestamp()) - 10,
        "nbf": int(now.timestamp()) - 10,
        "exp": int(now.timestamp()) + 600,
    }
    if aal is not None:
        payload["aal"] = aal
    if jti is not None:
        payload["jti"] = jti
    return str(pyjwt.encode(payload, _HS_SECRET, algorithm="HS256"))


def _setup_sec_app(*, require_mfa: bool = False) -> tuple[object, FakeAuthRepository, MutableClock, object]:
    settings = make_test_settings(
        SUPABASE_JWT_SECRET=SecretStr(_HS_SECRET),
        REQUIRE_PRIVILEGED_MFA=require_mfa,
        RATE_LIMIT_DEFAULT_PER_SEC=200,
        RATE_LIMIT_PREAUTH_PER_SEC=200,
    )
    app = create_app(settings)
    repo = FakeAuthRepository()
    clock = MutableClock(BASE_NOW)
    app.state.clock = clock
    app.state.auth_repo = repo
    app.state.nonce_store = FakeNonceStore()
    app.state.idempotency_store = FakeIdempotencyStore()
    app.state.rate_limiter = InMemoryGcraRateLimiter()
    app.state.cases_repo = InMemoryCasesRepository(cursor_signing_key=settings.cursor_signing_key_bytes)
    app.state.payments_repo = InMemoryPaymentsRepository(cursor_signing_key=settings.cursor_signing_key_bytes)
    app.state.investigator_repo = InMemoryInvestigatorRepository()
    return app, repo, clock, settings


async def test_sec001_bank_admin_cannot_escalate_roles_or_api_scopes() -> None:
    """SEC-001: BANK_ADMIN cannot grant platform roles, self-elevate, or mint admin scopes."""
    app, repo, clock, settings = _setup_sec_app()
    t_bank = uuid4()
    repo.register_tenant(t_bank, "PRBA", TenantKind.BANK)

    u_admin = uuid4()
    u_target = uuid4()
    u_nodal = uuid4()
    repo.memberships[(t_bank, u_admin, Role.BANK_ADMIN)] = ("Bank Admin", True)
    repo.memberships[(t_bank, u_nodal, Role.NODAL_OFFICER)] = ("Nodal Officer", True)

    tok_admin = _mint_hs_jwt(u_admin, settings.effective_jwt_issuer, clock.now())  # type: ignore[attr-defined]
    hdr = {"Authorization": f"Bearer {tok_admin}"}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as cli:  # type: ignore[arg-type]
        # 1. Cannot assign PLATFORM_ADMIN or CONSORTIUM_OPERATOR
        for forbidden_role in ("PLATFORM_ADMIN", "CONSORTIUM_OPERATOR"):
            r = await cli.post(
                "/v1/admin/memberships",
                headers={**hdr, "Idempotency-Key": f"esc-role-{forbidden_role}"},
                json={
                    "user_id": str(u_target),
                    "role": forbidden_role,
                    "display_name": "Escalated",
                    "active": True,
                },
            )
            assert r.status_code == HTTPStatus.FORBIDDEN

        # 2. Cannot self-modify own role membership
        r_self = await cli.post(
            "/v1/admin/memberships",
            headers={**hdr, "Idempotency-Key": "esc-self-001"},
            json={
                "user_id": str(u_admin),
                "role": "COMPLIANCE_OFFICER",
                "display_name": "Self Escalate",
                "active": True,
            },
        )
        assert r_self.status_code == HTTPStatus.FORBIDDEN

        # 3. Separation-of-duties: cannot stack COMPLIANCE_OFFICER onto NODAL_OFFICER
        r_stack = await cli.post(
            "/v1/admin/memberships",
            headers={**hdr, "Idempotency-Key": "esc-stack-001"},
            json={
                "user_id": str(u_nodal),
                "role": "COMPLIANCE_OFFICER",
                "display_name": "Stacked",
                "active": True,
            },
        )
        assert r_stack.status_code == HTTPStatus.FORBIDDEN

        # 4. Cannot mint API client with platform/consortium/approval scopes
        for bad_scope in (
            "admin:tenants",
            "admin:risk_feeds",
            "consortium:operate",
            "admin:models",
            "holds:approve",
            "reports:export_str",
        ):
            r_cli = await cli.post(
                "/v1/admin/api-clients",
                headers={**hdr, "Idempotency-Key": f"esc-scope-{bad_scope}"},
                json={"name": "escalated-cli", "scopes": [bad_scope]},
            )
            assert r_cli.status_code == HTTPStatus.FORBIDDEN

        # 5. Valid bank operational scope & analyst role still succeed
        r_ok_mem = await cli.post(
            "/v1/admin/memberships",
            headers={**hdr, "Idempotency-Key": "ok-mem-001"},
            json={
                "user_id": str(u_target),
                "role": "ANALYST",
                "display_name": "Analyst Target",
                "active": True,
            },
        )
        assert r_ok_mem.status_code == HTTPStatus.CREATED
        r_ok_cli = await cli.post(
            "/v1/admin/api-clients",
            headers={**hdr, "Idempotency-Key": "ok-cli-001"},
            json={"name": "payment-orch", "scopes": ["payments:score", "payments:read"]},
        )
        assert r_ok_cli.status_code == HTTPStatus.CREATED


async def test_sec005_mfa_aal2_and_logout_and_admin_session_revocation() -> None:
    """SEC-005: Privileged roles require aal2 when enabled; logout and admin revocation invalidate JWTs."""
    app, repo, clock, settings = _setup_sec_app(require_mfa=True)
    t_bank = uuid4()
    t_other = uuid4()
    repo.register_tenant(t_bank, "PRBA", TenantKind.BANK)
    repo.register_tenant(t_other, "PRBB", TenantKind.BANK)

    u_admin = uuid4()
    u_analyst = uuid4()
    u_other = uuid4()
    repo.memberships[(t_bank, u_admin, Role.BANK_ADMIN)] = ("Admin", True)
    repo.memberships[(t_bank, u_analyst, Role.ANALYST)] = ("Analyst", True)
    repo.memberships[(t_other, u_other, Role.ANALYST)] = ("Other", True)

    tok_admin_aal1 = _mint_hs_jwt(
        u_admin,
        settings.effective_jwt_issuer,  # type: ignore[attr-defined]
        clock.now(),
        aal="aal1",
        jti="jti-a1",
    )
    tok_admin_aal2 = _mint_hs_jwt(
        u_admin,
        settings.effective_jwt_issuer,  # type: ignore[attr-defined]
        clock.now(),
        aal="aal2",
        jti="jti-a2",
    )
    tok_analyst = _mint_hs_jwt(
        u_analyst,
        settings.effective_jwt_issuer,  # type: ignore[attr-defined]
        clock.now(),
        aal="aal1",
        jti="jti-an1",
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as cli:  # type: ignore[arg-type]
        # Analyst (non-privileged) allowed with aal1 on analyst routes
        assert (
            await cli.get("/v1/cases", headers={"Authorization": f"Bearer {tok_analyst}"})
        ).status_code == 200
        # Privileged admin blocked with aal1, allowed with aal2
        assert (
            await cli.get("/v1/admin/memberships", headers={"Authorization": f"Bearer {tok_admin_aal1}"})
        ).status_code == HTTPStatus.FORBIDDEN
        assert (
            await cli.get("/v1/admin/memberships", headers={"Authorization": f"Bearer {tok_admin_aal2}"})
        ).status_code == HTTPStatus.OK

        # Logout revokes current token immediately
        assert (
            await cli.post("/v1/auth/logout", headers={"Authorization": f"Bearer {tok_analyst}"})
        ).status_code == HTTPStatus.OK
        assert (
            await cli.get("/v1/me", headers={"Authorization": f"Bearer {tok_analyst}"})
        ).status_code == HTTPStatus.UNAUTHORIZED

        # Cross-tenant session revocation returns 404
        assert (
            await cli.post(
                f"/v1/admin/users/{u_other}:revoke-sessions",
                headers={"Authorization": f"Bearer {tok_admin_aal2}"},
            )
        ).status_code == HTTPStatus.NOT_FOUND

        # Admin revokes u_analyst's sessions -> older JWTs rejected; newer JWT works
        tok_analyst_old = _mint_hs_jwt(
            u_analyst,
            settings.effective_jwt_issuer,  # type: ignore[attr-defined]
            clock.now(),
            jti="jti-an-old",
        )
        assert (
            await cli.get("/v1/me", headers={"Authorization": f"Bearer {tok_analyst_old}"})
        ).status_code == 200
        assert (
            await cli.post(
                f"/v1/admin/users/{u_analyst}:revoke-sessions",
                headers={"Authorization": f"Bearer {tok_admin_aal2}"},
            )
        ).status_code == HTTPStatus.OK
        assert (
            await cli.get("/v1/me", headers={"Authorization": f"Bearer {tok_analyst_old}"})
        ).status_code == HTTPStatus.UNAUTHORIZED

        clock.advance(timedelta(seconds=20))
        tok_analyst_new = _mint_hs_jwt(
            u_analyst,
            settings.effective_jwt_issuer,  # type: ignore[attr-defined]
            clock.now(),
            jti="jti-an-new",
        )
        assert (
            await cli.get("/v1/me", headers={"Authorization": f"Bearer {tok_analyst_new}"})
        ).status_code == 200


async def test_sec006_policy_retired_sod_and_draft_self_approval_blocked() -> None:
    """SEC-006: Retired policy without distinct approval cannot activate; draft SoD enforced."""
    app, repo, clock, settings = _setup_sec_app()
    t_bank = uuid4()
    repo.register_tenant(t_bank, "PRBA", TenantKind.BANK)
    u_creator = uuid4()
    u_other_admin = uuid4()
    u_nodal = uuid4()
    repo.memberships[(t_bank, u_creator, Role.BANK_ADMIN)] = ("Creator", True)
    repo.memberships[(t_bank, u_other_admin, Role.BANK_ADMIN)] = ("Other Admin", True)
    repo.memberships[(t_bank, u_nodal, Role.NODAL_OFFICER)] = ("Nodal", True)

    # Seed a RETIRED policy with approved_by=None (legacy edge case)
    pay_repo: InMemoryPaymentsRepository = app.state.payments_repo  # type: ignore[attr-defined]
    await pay_repo.upsert_policy(
        PolicyRecord(
            tenant_id=t_bank,
            version="2026.01.1",
            content={
                "policy_version": "2026.01.1",
                "rules": [],
                "degraded": {"allow_below_paise": 1000, "else_action": "ALLOW"},
            },
            content_hash="abc",
            status=PolicyStatus.RETIRED,
            simulation=None,
            created_by=u_creator,
            approved_by=None,
            created_at=clock.now(),
            activated_at=None,
        ),
        actor=ActorContext(tenant_id=t_bank, actor_type=ActorType.USER, actor_id=str(u_creator)),
        at=clock.now(),
    )
    tok_other = _mint_hs_jwt(
        u_other_admin,
        settings.effective_jwt_issuer,
        clock.now(),  # type: ignore[attr-defined]
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as cli:  # type: ignore[arg-type]
        r_act = await cli.post(
            "/v1/admin/policies/2026.01.1:approve",
            headers={"Authorization": f"Bearer {tok_other}", "Idempotency-Key": "pol-ret-app-1"},
        )
        assert r_act.status_code == HTTPStatus.CONFLICT
        r_activate = await cli.post(
            "/v1/admin/policies/2026.01.1:activate",
            headers={"Authorization": f"Bearer {tok_other}", "Idempotency-Key": "pol-ret-act-1"},
        )
        assert r_activate.status_code == HTTPStatus.CONFLICT


def test_central_authorize_unit_rules() -> None:
    """Verify central authorize() enforces 404 cross-tenant, restricted case access, and draft SoD."""
    t_a = uuid4()
    t_b = uuid4()
    u_1 = uuid4()
    u_2 = uuid4()
    analyst = Principal(
        kind="USER",
        principal_id=f"user:{u_1}",
        tenant_id=t_a,
        tenant_code="PRBA",
        tenant_kind=TenantKind.BANK,
        roles=frozenset({Role.ANALYST}),
        permissions=frozenset({Permission.CASES_READ.value}),
        display_name="Analyst 1",
        user_id=u_1,
    )
    # Cross-tenant resource -> 404 NotFoundError
    with pytest.raises(NotFoundError):
        authorize(
            actor=analyst,
            action="case.read",
            resource=AuthzResource(kind="CASE", tenant_id=t_b, resource_id="c-1"),
            context=AuthzContext(env="test"),
        )
    # Restricted case assigned to another analyst -> 403 ForbiddenError
    with pytest.raises(ForbiddenError):
        authorize(
            actor=analyst,
            action="case.read",
            resource=AuthzResource(
                kind="CASE",
                tenant_id=t_a,
                resource_id="c-2",
                restricted=True,
                assignee_user_id=u_2,
            ),
            context=AuthzContext(env="test"),
        )
    # Assigned analyst allowed
    authorize(
        actor=analyst,
        action="case.read",
        resource=AuthzResource(
            kind="CASE",
            tenant_id=t_a,
            resource_id="c-2",
            restricted=True,
            assignee_user_id=u_1,
        ),
        context=AuthzContext(env="test"),
    )
    # Draft creator cannot approve own draft
    nodal = Principal(
        kind="USER",
        principal_id=f"user:{u_1}",
        tenant_id=t_a,
        tenant_code="PRBA",
        tenant_kind=TenantKind.BANK,
        roles=frozenset({Role.NODAL_OFFICER}),
        permissions=frozenset({Permission.INVESTIGATOR_REVIEW_DRAFT.value}),
        display_name="Nodal 1",
        user_id=u_1,
    )
    with pytest.raises(ForbiddenError):
        authorize(
            actor=nodal,
            action="draft.review",
            resource=AuthzResource(
                kind="AI_DRAFT",
                tenant_id=t_a,
                resource_id="d-1",
                created_by=f"user:{u_1}",
            ),
            context=AuthzContext(env="test"),
        )
