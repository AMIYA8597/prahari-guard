"""RFC 9457 application/problem+json exception handlers."""

from __future__ import annotations

from dataclasses import dataclass
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from prahari.core.errors import PrahariError
from prahari.core.logging import get_logger

PROBLEM_MEDIA_TYPE = "application/problem+json"
_logger = get_logger(__name__)


@dataclass(frozen=True)
class ProblemDetail:
    """Payload fields for an RFC 9457 problem+json response."""

    code: str
    title: str
    status: int
    detail: str
    instance: str
    errors: list[dict[str, Any]] | None = None


def _request_instance(request: Request) -> str:
    req_id = getattr(request.state, "request_id", None)
    return str(req_id) if req_id else str(request.url.path)


def problem_response(
    problem: ProblemDetail,
    *,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    """Build an RFC 9457 problem+json JSONResponse."""
    body: dict[str, Any] = {
        "type": f"urn:prahari:problem:{problem.code}",
        "title": problem.title,
        "status": problem.status,
        "detail": problem.detail,
        "instance": problem.instance,
    }
    if problem.errors:
        body["errors"] = problem.errors
    return JSONResponse(
        status_code=problem.status,
        content=body,
        media_type=PROBLEM_MEDIA_TYPE,
        headers=headers,
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Attach problem+json exception handlers to the FastAPI application."""

    @app.exception_handler(PrahariError)
    async def handle_prahari_error(request: Request, exc: PrahariError) -> JSONResponse:
        return problem_response(
            ProblemDetail(
                code=exc.code,
                title=exc.title,
                status=int(exc.http_status),
                detail=exc.detail,
                instance=_request_instance(request),
                errors=exc.errors or None,
            ),
            headers=exc.headers or None,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        formatted = [
            {
                "loc": [str(part) for part in err.get("loc", ())],
                "msg": str(err.get("msg", "Invalid value")),
                "type": str(err.get("type", "value_error")),
            }
            for err in exc.errors()
        ]
        return problem_response(
            ProblemDetail(
                code="validation_error",
                title="Validation Error",
                status=HTTPStatus.UNPROCESSABLE_ENTITY,
                detail="Request validation failed",
                instance=_request_instance(request),
                errors=formatted,
            )
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        status_code = exc.status_code
        code_map = {
            HTTPStatus.UNAUTHORIZED: "unauthenticated",
            HTTPStatus.FORBIDDEN: "forbidden",
            HTTPStatus.NOT_FOUND: "not_found",
            HTTPStatus.CONFLICT: "conflict",
            HTTPStatus.REQUEST_ENTITY_TOO_LARGE: "payload_too_large",
            HTTPStatus.TOO_MANY_REQUESTS: "rate_limited",
            HTTPStatus.SERVICE_UNAVAILABLE: "dependency_unavailable",
        }
        try:
            http_status = HTTPStatus(status_code)
            code = code_map.get(http_status, f"http_{status_code}")
            title = http_status.phrase
        except ValueError:
            code = f"http_{status_code}"
            title = "HTTP Error"

        return problem_response(
            ProblemDetail(
                code=code,
                title=title,
                status=status_code,
                detail=str(exc.detail) if exc.detail else title,
                instance=_request_instance(request),
            ),
            headers=dict(exc.headers) if exc.headers else None,
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        _logger.exception(
            "unhandled_exception",
            path=str(request.url.path),
            method=request.method,
            exc_type=type(exc).__name__,
        )
        return problem_response(
            ProblemDetail(
                code="internal_error",
                title="Internal Server Error",
                status=HTTPStatus.INTERNAL_SERVER_ERROR,
                detail="An unexpected internal error occurred.",
                instance=_request_instance(request),
            )
        )
