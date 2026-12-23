"""Prometheus metrics registry matching Section S12."""

from __future__ import annotations

from prometheus_client import Counter, Gauge, Histogram

SCORE_LATENCY_SECONDS = Histogram(
    "prahari_score_latency_seconds",
    "Server-side payment scoring latency in seconds.",
    labelnames=["degraded"],
    buckets=(0.005, 0.01, 0.02, 0.03, 0.05, 0.075, 0.1, 0.15, 0.25, 0.5),
)

SCORE_STAGE_SECONDS = Histogram(
    "prahari_score_stage_seconds",
    "Latency breakdown by scoring stage in seconds.",
    labelnames=["stage"],
    buckets=(0.001, 0.005, 0.01, 0.02, 0.04, 0.08, 0.15, 0.3),
)

DECISIONS_TOTAL = Counter(
    "prahari_decisions_total",
    "Total payment scoring decisions by final action.",
    labelnames=["action"],
)

FEATURE_STORE_ERRORS_TOTAL = Counter(
    "prahari_feature_store_errors_total",
    "Total online feature-store errors by implementation.",
    labelnames=["impl"],
)

DEGRADED_DECISIONS_TOTAL = Counter(
    "prahari_degraded_decisions_total",
    "Total payment decisions made in degraded mode.",
)

JOBS_TOTAL = Counter(
    "prahari_jobs_total",
    "Total background jobs processed by kind and terminal status.",
    labelnames=["kind", "status"],
)

JOB_QUEUE_DEPTH = Gauge(
    "prahari_job_queue_depth",
    "Current count of queued background jobs.",
)

JOB_LAG_SECONDS = Histogram(
    "prahari_job_lag_seconds",
    "Delay between job run_at and execution start in seconds.",
    buckets=(0.1, 0.5, 1.0, 5.0, 15.0, 60.0, 300.0, 900.0),
)

SWEEPER_LAG_SECONDS = Histogram(
    "prahari_sweeper_lag_seconds",
    "Delay between deadline and sweeper execution in seconds.",
    labelnames=["sweeper"],
    buckets=(1.0, 10.0, 60.0, 300.0, 900.0, 3600.0),
)

HOLDS_ACTIVE = Gauge(
    "prahari_holds_active",
    "Active SOP holds by scope.",
    labelnames=["scope"],
)

SOP_BREACHES_TOTAL = Counter(
    "prahari_sop_breaches_total",
    "Total SOP SLA breaches detected by kind.",
    labelnames=["kind"],
)

TRACE_DURATION_SECONDS = Histogram(
    "prahari_trace_duration_seconds",
    "Golden-hour trace execution duration in seconds.",
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0),
)

HTTP_REQUESTS_TOTAL = Counter(
    "prahari_http_requests_total",
    "Total HTTP requests by route template and status code.",
    labelnames=["route", "status"],
)

RATE_LIMITED_TOTAL = Counter(
    "prahari_rate_limited_total",
    "Total rate-limited HTTP requests.",
)

SECURITY_EVENTS_TOTAL = Counter(
    "prahari_security_events_total",
    "Total security-relevant events by category and outcome.",
    labelnames=["event", "outcome"],
)

WEBHOOK_DELIVERIES_TOTAL = Counter(
    "prahari_webhook_deliveries_total",
    "Webhook delivery job outcomes (delivered, failed, not_configured)",
    ["outcome"],
)

IDEMPOTENCY_STORE_ERRORS_TOTAL = Counter(
    "prahari_idempotency_store_errors_total",
    "Idempotency bookkeeping failures after the handler ran (operation: complete, release).",
    ["operation"],
)
