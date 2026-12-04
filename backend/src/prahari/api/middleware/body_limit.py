"""Request body size limit middleware returning RFC 9457 413 payload_too_large."""

from __future__ import annotations

from http import HTTPStatus

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from prahari.api.errors import ProblemDetail, problem_response


class _PayloadTooLargeError(Exception):
    """Internal control-flow signal when streamed request body exceeds max bytes."""


class BodyLimitMiddleware:
    """Pure ASGI middleware enforcing max body size without buffering large payloads."""

    def __init__(self, app: ASGIApp, *, default_max_bytes: int, batch_max_bytes: int) -> None:
        self._app = app
        self._default_max_bytes = default_max_bytes
        self._batch_max_bytes = batch_max_bytes

    def _limit_for_path(self, path: str) -> int:
        if path.endswith(":batch") or path.startswith("/v1/admin/risk-feeds/"):
            return self._batch_max_bytes
        return self._default_max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        path = str(scope.get("path", ""))
        limit = self._limit_for_path(path)
        headers = {k.lower(): v for k, v in scope.get("headers", [])}
        content_length_raw = headers.get(b"content-length")
        if content_length_raw is not None:
            try:
                content_length = int(content_length_raw.decode("ascii"))
            except ValueError:
                content_length = -1
            if content_length > limit:
                resp = problem_response(
                    ProblemDetail(
                        code="payload_too_large",
                        title="Payload Too Large",
                        status=HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                        detail=f"Request body exceeds limit of {limit} bytes.",
                        instance=path,
                    )
                )
                await resp(scope, receive, send)
                return

        received_bytes = 0

        async def limited_receive() -> Message:
            nonlocal received_bytes
            message = await receive()
            if message["type"] == "http.request":
                received_bytes += len(message.get("body", b""))
                if received_bytes > limit:
                    raise _PayloadTooLargeError
            return message

        try:
            await self._app(scope, limited_receive, send)
        except _PayloadTooLargeError:
            resp = problem_response(
                ProblemDetail(
                    code="payload_too_large",
                    title="Payload Too Large",
                    status=HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                    detail=f"Request body exceeds limit of {limit} bytes.",
                    instance=path,
                )
            )
            await resp(scope, receive, send)
