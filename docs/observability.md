# Prahari Backend — Observability (v1.0)

> Source: PRAHARI Layer 1 Backend Master Prompt Pack — Block S, Section S12.

## S12. Observability

- **Logs (structlog JSON):** `ts, level, event, request_id, tenant_code, principal_type, route, status, latency_ms, txn_ref (hashed), decision_id, job_id, job_kind`. Redaction processor runs last.
- **Metrics (Prometheus):** `prahari_score_latency_seconds{degraded}` histogram (buckets 5–500 ms), `prahari_score_stage_seconds{stage}`, `prahari_decisions_total{action}`, `prahari_feature_store_errors_total{impl}`, `prahari_degraded_decisions_total`, `prahari_jobs_total{kind,status}`, `prahari_job_queue_depth`, `prahari_job_lag_seconds`, `prahari_sweeper_lag_seconds{sweeper}`, `prahari_holds_active{scope}`, `prahari_sop_breaches_total{kind}`, `prahari_trace_duration_seconds`, `prahari_http_requests_total{route,status}`, `prahari_rate_limited_total`.
- **Tracing:** OpenTelemetry spans for request → feature fetch → model → policy → DB; exporter off by default, OTLP endpoint configurable (free tiers of hosted tracing tools work).
- **Server-Timing header** on scoring for demo visibility.
- **Health:** `/health/live` (process), `/health/ready` (DB `select 1` plus a `to_regclass('prahari.tenants')` schema check under the API role, Redis `PING`, and clamd `PING` when ClamAV is configured).
