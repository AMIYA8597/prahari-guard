"""Centralized authorization service enforcing RBAC, ABAC, tenant isolation, MFA, and SoD."""

from __future__ import annotations

from prahari.core.errors import ForbiddenError, NotFoundError
from prahari.core.logging import emit_security_event
from prahari.domain.authz import (
    AuthzContext,
    AuthzResource,
    Principal,
    evaluate_authorization,
)


def authorize(
    *,
    actor: Principal,
    action: str,
    resource: AuthzResource | None = None,
    context: AuthzContext | None = None,
) -> None:
    """Enforce central authorization decision and emit structured security log on denial."""
    decision = evaluate_authorization(
        actor=actor,
        action=action,
        resource=resource,
        context=context,
    )
    if decision.allowed:
        return

    emit_security_event(
        "authorization_denied",
        outcome=f"http_{decision.http_status}",
        severity="warning",
        action=action,
        principal_id=actor.principal_id,
        tenant_code=actor.tenant_code,
        http_status=decision.http_status,
        reason=decision.reason,
        resource_kind=resource.kind if resource else None,
        resource_id=resource.resource_id if resource else None,
    )
    if decision.http_status == 404:  # noqa: PLR2004
        raise NotFoundError(decision.reason)
    raise ForbiddenError(decision.reason)
