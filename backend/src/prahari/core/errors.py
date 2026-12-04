"""Domain and platform exception hierarchy mapped to RFC 9457 problem+json."""

from __future__ import annotations

from http import HTTPStatus
from typing import Any


class PrahariError(Exception):
    """Base error for all expected application and domain failures."""

    code: str = "internal_error"
    http_status: int = HTTPStatus.INTERNAL_SERVER_ERROR
    title: str = "Internal Server Error"

    def __init__(
        self,
        detail: str | None = None,
        *,
        errors: list[dict[str, Any]] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.detail = detail or self.title
        self.errors = errors or []
        self.headers = headers or {}
        super().__init__(self.detail)


class ValidationError(PrahariError):
    code = "validation_error"
    http_status = HTTPStatus.UNPROCESSABLE_ENTITY
    title = "Validation Error"


class UnauthenticatedError(PrahariError):
    code = "unauthenticated"
    http_status = HTTPStatus.UNAUTHORIZED
    title = "Unauthenticated"


class ForbiddenError(PrahariError):
    code = "forbidden"
    http_status = HTTPStatus.FORBIDDEN
    title = "Forbidden"


class NotFoundError(PrahariError):
    code = "not_found"
    http_status = HTTPStatus.NOT_FOUND
    title = "Not Found"


class ConflictError(PrahariError):
    code = "conflict"
    http_status = HTTPStatus.CONFLICT
    title = "Conflict"


class IdempotencyConflictError(PrahariError):
    code = "idempotency_conflict"
    http_status = HTTPStatus.CONFLICT
    title = "Idempotency Conflict"


class IdempotencyInProgressError(PrahariError):
    code = "idempotency_in_progress"
    http_status = HTTPStatus.CONFLICT
    title = "Idempotency In Progress"


class InvalidStateTransitionError(PrahariError):
    code = "invalid_state_transition"
    http_status = HTTPStatus.CONFLICT
    title = "Invalid State Transition"


class SopViolationError(PrahariError):
    code = "sop_violation"
    http_status = HTTPStatus.UNPROCESSABLE_ENTITY
    title = "SOP Violation"


class UnknownEvidenceError(PrahariError):
    code = "unknown_evidence"
    http_status = HTTPStatus.UNPROCESSABLE_ENTITY
    title = "Unknown Evidence Identifier"


class PolicyInvalidError(PrahariError):
    code = "policy_invalid"
    http_status = HTTPStatus.UNPROCESSABLE_ENTITY
    title = "Invalid Policy"


class PayloadTooLargeError(PrahariError):
    code = "payload_too_large"
    http_status = HTTPStatus.REQUEST_ENTITY_TOO_LARGE
    title = "Payload Too Large"


class RateLimitedError(PrahariError):
    code = "rate_limited"
    http_status = HTTPStatus.TOO_MANY_REQUESTS
    title = "Too Many Requests"


class DependencyUnavailableError(PrahariError):
    code = "dependency_unavailable"
    http_status = HTTPStatus.SERVICE_UNAVAILABLE
    title = "Dependency Unavailable"


class InternalServerError(PrahariError):
    code = "internal_error"
    http_status = HTTPStatus.INTERNAL_SERVER_ERROR
    title = "Internal Server Error"
