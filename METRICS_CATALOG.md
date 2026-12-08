# PRAHARI Metrics Catalog

All Prometheus metrics below are defined in `backend/src/prahari/core/metrics.py` and exposed on `GET /metrics` (protected by constant-time Bearer `METRICS_TOKEN` authentication).

| Metric Name | Type | Labels | Purpose & Buckets |
| --- | --- | --- | --- |
| `prahari_score_latency_seconds` | Histogram | `degraded` | Total server-side payment scoring latency. Buckets: `0.005, 0.01, 0.02, 0.03, 0.05, 0.075, 0.1, 0.15, 0.25, 0.5` |
| `prahari_score_stage_seconds` | Histogram | `stage` | Per-stage breakdown (`features`, `model`, `policy`). Buckets: `0.001, 0.005, 0.01, 0.02, 0.04, 0.08, 0.15, 0.3` |
| `prahari_decisions_total` | Counter | `action` | Total payment scoring decisions partitioned by `DecisionAction` (`ALLOW`, `WARN`, `DELAY`, `TRUSTED_CONFIRM`, `HOLD_FOR_REVIEW`, `DECLINE`) |
| `prahari_feature_store_errors_total` | Counter | `impl` | Online feature-store timeouts/errors partitioned by implementation (`primary`, `fallback`) |
| `prahari_degraded_decisions_total` | Counter | — | Total payment scoring decisions evaluated under degraded feature availability |
| `prahari_jobs_total` | Counter | `kind`, `status` | Background jobs processed partitioned by job kind and terminal status |
| `prahari_job_queue_depth` | Gauge | — | Current queued background jobs count |
| `prahari_job_lag_seconds` | Histogram | — | Queue lag between `run_at` and worker execution start (`0.1` to `900.0` s) |
| `prahari_sweeper_lag_seconds` | Histogram | `sweeper` | Lag between deadline and sweeper execution (`1.0` to `3600.0` s) |
| `prahari_holds_active` | Gauge | `scope` | Active SOP hold count partitioned by scope |
| `prahari_sop_breaches_total` | Counter | `kind` | SOP SLA deadline breaches detected partitioned by kind |
| `prahari_trace_duration_seconds` | Histogram | — | Downstream fund trace computation duration (`0.01` to `10.0` s) |
| `prahari_http_requests_total` | Counter | `route`, `status` | Total HTTP responses partitioned by matched FastAPI route template and status code |
| `prahari_rate_limited_total` | Counter | — | Total HTTP requests rejected by GCRA rate limiting (`HTTP 429`) |
| `prahari_security_events_total` | Counter | `event`, `outcome` | Total security-relevant audit/auth events partitioned by event name and outcome |
