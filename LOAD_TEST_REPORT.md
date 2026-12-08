# PRAHARI Load Test Report

- **Date**: 2026-12-05
- **Target**: `POST /v1/payments/score` (HMAC-SHA256 signed bank-orchestrator ingestion & pre-debit risk scoring endpoint)
- **Driver**: Headless Locust (`backend/tests/perf/locustfile.py`) invoked via `scripts/run_live_load_test.py`
- **Target Host**: `http://127.0.0.1:8019` (single Uvicorn worker, `InMemoryFeatureStore`, `InMemoryPaymentsRepository`, `RATE_LIMIT_SCORE_PER_SEC=10000`)
- **Raw CSV Artifact**: `evidence/locust_scoring_stats.csv`

---

## 1. Test Configuration

- **Simulated Virtual Users (`-u`)**: 20 concurrent `PaymentScoringUser` instances
- **Spawn Rate (`-r`)**: 10 users/sec
- **Duration (`-t`)**: 10 seconds
- **Inter-request wait**: `between(0.01, 0.05)` seconds
- **Payload**: Valid UPI `ScorePaymentRequest` (`PRBA0000001:100000001` / `CIF-PRBA-000001`, 500,000 paise) signed per request via `build_signed_headers(...)` (API key + nonce + HMAC-SHA256 body digest).

---

## 2. Measured Results (`evidence/locust_scoring_stats.csv`)

| Metric | Measured Value |
| --- | ---: |
| Total Requests (`POST /v1/payments/score`) | **593** |
| Failure Count | **0 (0.00%)** |
| Sustained Throughput | **77.60 req/s** |
| Min Response Time | **11.57 ms** |
| Median (p50) Response Time | **200 ms** |
| Average Response Time | **200.76 ms** |
| 90th Percentile (p90) | **270 ms** |
| 95th Percentile (p95) | **300 ms** |
| 98th Percentile (p98) | **330 ms** |
| 99th Percentile (p99) | **350 ms** |
| Max Response Time | **355.77 ms** |
| Average Response Size | **495.66 bytes** |
| Exit Code | **0** |

---

## 3. Interpretation & Concurrency Analysis

1. **Zero Errors Under HMAC Replay & Idempotency Enforcement**: All 593 concurrent requests authenticated via API key + HMAC-SHA256 signature verification, passed nonce replay protection, scored the payment, and returned `HTTP 200 OK` without HTTP 429, 422, or 500 responses.
2. **Event-Loop Serialization Under 20 Concurrent Signers**: Single-process Uvicorn + single-threaded Python CPU HMAC verification and scoring on localhost yielded ~77.6 req/s with client-observed p50 = 200 ms / p95 = 300 ms under concurrent burst queuing (vs `< 30 ms` p95 server latency when executed sequentially in `test_scoring_perf.py`).
3. **Production Scaling Implication**: Horizontal scaling across multiple stateless API workers behind a load balancer backed by Redis (online features + GCRA rate limit) and pooled Postgres (`asyncpg`) is required to maintain sub-50 ms p95 under >100 concurrent orchestrator connections.

---

## 4. Part 6 Reproduction & Live PG18 Concurrency Addendum

- **Locust Reproduction (`evidence/part6_locust_scoring_stats.csv`, 20 users / 10 s, InMemory)**: `588 / 588` requests (`0` failures), `66.48 req/s`, `p50 = 240 ms`, `p95 = 390 ms`, `p99 = 520 ms`, `max = 539.32 ms`.
- **Live PG18 Concurrent Burst (`scratch/m7_pg18_perf.json`, 20 simultaneous `POST /v1/payments/score` requests under `tenant_tx` + `PostgresFeatureStore`)**: `20 / 20` succeeded (`HTTP 200`), total wall time `1,659.58 ms`, `p50 = 1,583.39 ms`, `p99 = 1,647.01 ms`. Same-tenant write throughput is intentionally serialized by `pg_advisory_xact_lock` maintaining strict gapless `audit_log` hash-chain sequencing.
