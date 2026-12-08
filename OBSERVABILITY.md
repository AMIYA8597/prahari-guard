# PRAHARI Observability Guide

PRAHARI exposes structured JSON logs, Prometheus operational metrics, request correlation headers, stage-level timing headers, and liveness/readiness health checks across the backend API and BFF proxy.

---

## 1. Health & Readiness Endpoints

| Endpoint | Auth | Checks Performed | Response Shape |
| --- | --- | --- | --- |
| `GET /health/live` | Public | FastAPI ASGI process alive | `{"status": "ok"}` |
| `GET /health/ready` | Public | Postgres connectivity (`select 1`, `to_regclass('prahari.tenants') is not null`, 3.0 s timeout) + optional Redis `ping()` (2.0 s timeout) | `{"status": "ready", "components": {"db": "ok", "redis": "ok" \| "skipped"}}` |
| `GET /version` | Public | Service metadata & active environment | `{"name": "prahari", "version": ..., "env": ...}` |
| `GET /metrics` | Bearer `METRICS_TOKEN` | Prometheus text format (`CONTENT_TYPE_LATEST`) | Prometheus scrape payload |

---

## 2. Request Correlation & Server-Timing Headers

- **Request ID (`RequestIdMiddleware`)**: Accepts inbound `X-Request-Id` matching `^[A-Za-z0-9._\-]{1,128}$` or generates a UUIDv7 via `new_id()`. Binds `request_id` into `structlog` contextvars, clears context in `finally`, and echoes `X-Request-Id` on every response.
- **Stage Latency (`TimingMiddleware`)**: Attaches `ServerTimingRecorder` to `request.state.timing`, appends `"total"` duration in milliseconds, increments `prahari_http_requests_total`, and emits `Server-Timing` on `/v1/payments/score` (e.g., `features`, `model`, `policy`, `total`) and multi-stage routes.

---

## 3. Structured Telemetry & Security Monitoring

- All logs flow through `structlog` configured in `backend/src/prahari/core/logging.py` with mandatory `redact_pii_processor` running immediately before `JSONRenderer()`.
- Security events emitted through `emit_security_event(event, outcome=..., severity=...)` increment `prahari_security_events_total{event, outcome}` and log structured redacted alerts.
- OpenTelemetry SDK support (`OTEL_EXPORTER_OTLP_ENDPOINT`) is configurable as an optional dependency in `backend/pyproject.toml` without blocking request execution when unset.
