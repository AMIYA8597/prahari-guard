"""Request-ID correlation middleware."""

from __future__ import annotations

import re

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from prahari.core.ids import new_id
from prahari.core.logging import bind_log_context, clear_log_context

_SAFE_REQ_ID_RE = re.compile(r"^[A-Za-z0-9._\-]{1,128}$")


class RequestIdMiddleware(BaseHTTPMiddleware):
    """Accept a valid X-Request-Id header or generate a UUIDv7, bind log context, and echo it."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        raw = request.headers.get("X-Request-Id", "").strip()
        request_id = raw if _SAFE_REQ_ID_RE.fullmatch(raw) else str(new_id())
        request.state.request_id = request_id
        bind_log_context(request_id=request_id)
        try:
            response = await call_next(request)
        finally:
            clear_log_context()
        response.headers["X-Request-Id"] = request_id
        return response
