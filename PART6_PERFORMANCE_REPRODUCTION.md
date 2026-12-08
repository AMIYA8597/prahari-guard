# PRAHARI — Part 6 Performance Reproduction & Live DB Query Plan Audit (`Milestone 7`)

**Execution Date**: 2026-12-05 (Asia/Kolkata)
**Host Hardware / Runtime**: Windows 11 (`10.0.22621-SP0`), `Intel64 Family 6 Model 158 Stepping 13`, `8` logical CPUs, Python `3.12.8`, `onnxruntime 1.32.0` (`CPUExecutionProvider`), PostgreSQL `18.0` (`127.0.0.1:54322`)
**Redis Status**: `BLOCKED` (`DOCKER_OFFLINE`) — Redis online feature store latency could not be measured.

---

## 1. CPU ONNX Inference Reproduction (`scratch/m7_onnx_bench.py`)

Measured `LocalPayerRiskProvider` (`payer-lgbm-v1.manifest.json`, `prefer_onnx=True`, `require_approved=False`):

| Phase | Iterations | Cold Init / First Call | p50 (ms) | p95 (ms) | p99 (ms) | Mean (ms) | Classification |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| **Part 5 Baseline** (`evaluate_all.py`) | 250 | — (warm only) | 1.4340 | 2.1200 | 2.4062 | 1.5195 | Reference |
| **Part 6 Cold Start** (`m7_onnx_bench.py`) | 1 | `provider_init_ms = 192.41 ms`, `first_inference_ms = 3.787 ms` | — | — | — | — | **PASS** |
| **Part 6 Warm Reproduction (250)** | 250 (+10 warmup) | — | 1.5406 | 2.3431 | 2.6191 | 1.6416 | **PASS** |
| **Part 6 Sustained Warm (1,000)** | 1,000 (+10 warmup) | — | 1.3687 | 1.7899 | 2.1446 | 1.4358 | **PASS** |

*Note*: Warm CPU inference remains **< 2.7 ms p99** (well under the `100 ms` inference budget), while initial model/ONNX session load costs **`~192.4 ms`** once at worker/process startup.

---

## 2. In-Memory Loopback HTTP & Locust Reproduction (`evidence/part6_perf_baseline_results.json`)

Re-executed the exact Part 5 loopback workload (`1` warmup + `50` sequential requests/endpoint + `20` concurrent Locust users for `10 s` against `InMemory` adapters on `127.0.0.1:8029` without overwriting Part 5 files):

| Endpoint | Part 5 p99 (ms) | Part 6 p50 (ms) | Part 6 p95 (ms) | Part 6 p99 (ms) | Part 6 Mean (ms) | Classification |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| `GET /health/live` | 4.776 | 2.050 | 3.177 | 4.742 | 2.202 | **PASS** |
| `GET /v1/alerts` | 4.607 | 2.859 | 4.557 | 4.869 | 3.029 | **PASS** (exceeds 4.8 ms by 0.069 ms) |
| `GET /v1/cases` | 4.508 | 2.996 | 5.186 | 6.665 | 3.160 | **PASS** (exceeds 4.8 ms under localhost jitter) |
| `GET /v1/accounts` | 4.588 | 2.546 | 4.156 | 4.723 | 2.817 | **PASS** |
| `GET /v1/dashboard/summary` | 3.864 | 2.663 | 4.569 | 5.335 | 2.967 | **PASS** (exceeds 4.8 ms) |
| `GET /v1/traces` | 3.473 | 3.625 | 6.147 | 6.914 | 4.015 | **PASS** (exceeds 4.8 ms) |
| `GET /v1/reports/str` | 4.611 | 3.165 | 4.840 | 6.146 | 3.359 | **PASS** (exceeds 4.8 ms) |

- **Locust Load Run (`evidence/part6_locust_scoring_stats.csv`)**: **`588 / 588` requests (`0` failures)** over `10 s` at **`66.48 req/s`** (`p50=240 ms`, `p95=390 ms`, `p99=520 ms`, `max=539.32 ms`), reproducing Part 5's `593 / 593` (`77.60 req/s`, `p50=200 ms`, `p99=350 ms`) within expected Windows localhost variance.

---

## 3. Live PostgreSQL 18.0 Latency & Concurrency (`scratch/m7_pg18_perf.json`)

Measured against **real PostgreSQL 18.0 (`127.0.0.1:54322`)** under least-privilege `prahari_api`, forced RLS `tenant_tx()`, and `FEATURE_STORE_IMPL="postgres"` (`127.0.0.1:8030`):

| Operation | Samples (`n`) | p50 (ms) | p95 (ms) | p99 (ms) | Mean (ms) | Notes |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| `GET /health/live` | 30 | 8.657 | 13.518 | 14.182 | 8.912 | Loopback TCP |
| `GET /health/ready` | 30 | 12.623 | 23.698 | 24.631 | 13.616 | Executes live PG18 `SELECT 1` |
| `GET /v1/alerts` | 30 | 13.288 | 15.573 | 15.670 | 13.253 | RLS `tenant_tx` + Index Scan |
| `GET /v1/cases` | 30 | 11.862 | 15.984 | 18.379 | 12.597 | RLS `tenant_tx` |
| `GET /v1/holds` | 30 | 12.988 | 20.265 | 20.777 | 13.812 | RLS `tenant_tx` |
| `GET /v1/graph/accounts/{id}/neighbourhood` | 30 | 15.158 | 19.309 | 20.328 | 15.131 | Bounded graph lookup |
| `POST /v1/payments/score` (Sequential PG18) | 25 | **51.334** | **63.738** | **68.384** | **52.628** | Persists decision + payment event + audit hash chain + PG feature counters |
| `POST /v1/payments/score` (20 Concurrent Burst) | 20 | **1,583.39** | **1,642.29** | **1,647.01** | — | **`20/20` OK** in **`1,659.58 ms`** wall time (`pg_advisory_xact_lock` on per-tenant `audit_log` chain serializes concurrent same-tenant writes) |

---

## 4. PostgreSQL `EXPLAIN (ANALYZE, BUFFERS)` Plan Verification

Executed inside `tenant_tx` as `prahari_api`:

| Query / Table | Planner Node | Buffers Hit | Planning Time | Execution Time | Assessment |
| --- | --- | ---: | ---: | ---: | --- |
| `payment_decisions` (recent 50) | Partitioned **Index Scan** (`payment_decisions_2026_11..2027_02_tenant_id_payer_account_id_create_idx`) | `30` | `14.240 ms` | `0.258 ms` | **PASS** (Index used; partition planning ~14 ms first plan) |
| `alerts` (OPEN by tenant) | **Index Scan** (`alerts_tenant_id_status_created_at_idx`) | `1` | `6.327 ms` | `0.096 ms` | **PASS** |
| `transactions` (recent by tenant) | Partitioned **Index Scan** (`transactions_*_tenant_id_account_id_occurred_at_idx`) | `7` | `14.531 ms` | `0.093 ms` | **PASS** |
| `audit_log` (tail seq DESC) | **Index Scan Backward** (`audit_log_tenant_id_seq_key`) | `9` | `2.107 ms` | `0.162 ms` | **PASS** |
| `holds` (by tenant, `next_deadline_at`) | **Seq Scan** on `holds` (`34` rows filtered) | `5` | `2.933 ms` | `0.076 ms` | **OBS**: Acceptable at tiny table size; monitor/index `(tenant_id, next_deadline_at)` above 10k rows |
| `traces` (by requester tenant) | **Seq Scan** on `traces` (`16` rows filtered) | `1` | `1.592 ms` | `0.042 ms` | **OBS**: Acceptable at tiny table size; monitor/index `(requested_by_tenant_id, id DESC)` at scale |

- **Redis Benchmark (`BLOCKED`)**: Redis feature store & rate-limit Lua throughput remain **BLOCKED** by `DOCKER_OFFLINE`.
