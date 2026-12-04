"""Server-Timing and Prometheus HTTP request timing middleware."""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from prahari.core.metrics import HTTP_REQUESTS_TOTAL


@dataclass
class ServerTimingRecorder:
    """Collects per-stage durations (in milliseconds) for Server-Timing headers."""

    stages: list[tuple[str, float]] = field(default_factory=list)

    def add(self, name: str, duration_ms: float) -> None:
        self.stages.append((name, round(duration_ms, 2)))

    def format_header(self) -> str:
        return ", ".join(f"{name};dur={dur:.2f}" for name, dur in self.stages)


class TimingMiddleware(BaseHTTPMiddleware):
    """Measures total request duration, exposes ServerTimingRecorder, and increments request metrics."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        recorder = ServerTimingRecorder()
        request.state.timing = recorder
        start = time.perf_counter()
        response = await call_next(request)
        total_ms = (time.perf_counter() - start) * 1000.0
        recorder.add("total", total_ms)

        route_obj = request.scope.get("route")
        route_path = getattr(route_obj, "path", request.url.path)
        HTTP_REQUESTS_TOTAL.labels(route=str(route_path), status=str(response.status_code)).inc()

        if len(recorder.stages) > 1 or request.url.path == "/v1/payments/score":
            response.headers["Server-Timing"] = recorder.format_header()
        rl_headers: dict[str, str] | None = getattr(request.state, "rate_limit_headers", None)
        if rl_headers:
            for k, v in rl_headers.items():
                response.headers.setdefault(k, v)
        return response
