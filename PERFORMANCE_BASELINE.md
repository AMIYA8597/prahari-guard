# PRAHARI Performance Baseline Report

- **Date**: 2026-12-05
- **Measurement Scope**: Loopback HTTP API latency against ephemeral Uvicorn/FastAPI (`127.0.0.1:8019`, in-memory repository/feature store adapters), in-process ASGI scoring latency benchmark (`T-PAY-13`), and CPU ONNX inference microbenchmark (`ai/scripts/evaluate_all.py`).
- **Simulation Note**: Database and Redis latency are excluded when running with in-memory adapters because local Docker Desktop (`com.docker.service`) is stopped in this environment. Live Postgres + Redis latency must be re-measured in staging with Docker/Supabase running.

---

## 1. Loopback HTTP Endpoint Latencies (`scripts/run_live_load_test.py`)

Measured over TCP loopback HTTP (`127.0.0.1:8019`) after 1 warmup request, **50 sequential requests per endpoint**:

| Endpoint | Samples (`n`) | p50 (ms) | p95 (ms) | p99 (ms) | Mean (ms) | Source Evidence |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| `GET /health/live` | 50 | 1.709 | 4.056 | 4.776 | 2.114 | `evidence/perf_baseline_results.json` |
| `GET /v1/alerts` | 50 | 2.484 | 4.171 | 4.607 | 2.682 | `evidence/perf_baseline_results.json` |
| `GET /v1/cases` | 50 | 2.437 | 4.304 | 4.508 | 2.805 | `evidence/perf_baseline_results.json` |
| `GET /v1/accounts` | 50 | 2.507 | 4.097 | 4.588 | 2.658 | `evidence/perf_baseline_results.json` |
| `GET /v1/dashboard/summary` | 50 | 2.401 | 3.255 | 3.864 | 2.549 | `evidence/perf_baseline_results.json` |
| `GET /v1/traces` | 50 | 2.490 | 3.343 | 3.473 | 2.591 | `evidence/perf_baseline_results.json` |
| `GET /v1/reports/str` | 50 | 2.524 | 3.541 | 4.611 | 2.709 | `evidence/perf_baseline_results.json` |

---

## 2. Pre-Debit Payment Scoring SLA (`T-PAY-13`)

- **Test**: `backend/tests/perf/test_scoring_perf.py::test_scoring_p95_under_30ms_t_pay_13`
- **Condition**: 50 HMAC-SHA256 signed `POST /v1/payments/score` requests via ASGI transport with `InMemoryFeatureStore` and `BaselinePayerModel`.
- **Assertion & Outcome**: `PASSED` — server-measured `server_latency_ms` at 95th percentile is strictly below `30.0 ms` (`assert p95 < 30.0`).

---

## 3. CPU ONNX Inference Microbenchmark (`ai/scripts/evaluate_all.py`)

Measured on Windows 11 CPU via `onnxruntime` for the exported `payer-lgbm-v1` ONNX pipeline (`ai/artifacts/reports/full_evaluation_summary.json`):

| Metric | Measured Value | Target | Status |
| --- | ---: | ---: | --- |
| p50 single-row latency | 1.4340 ms | <= 15 ms | PASS |
| p95 single-row latency | 2.1200 ms | <= 30 ms | PASS |
| p99 single-row latency | 2.4062 ms | <= 50 ms | PASS |
| Mean single-row latency | 1.5195 ms | — | PASS |

---

## 4. Part 6 Reproduction & Live PG18 Verification (`PART6_PERFORMANCE_REPRODUCTION.md`)

- **In-Memory Loopback Re-run (`evidence/part6_perf_baseline_results.json`)**: `p50` `2.050–3.625 ms`, `p99` `4.723–6.914 ms` across the same 7 endpoints (5 of 7 exceeded Part 5's `4.8 ms` p99 threshold on Windows localhost jitter up to `6.914 ms`).
- **ONNX CPU Reproduction**: `provider_init_ms = 192.41 ms`, `first_inference_ms = 3.787 ms`; warm `n=250` `p50 = 1.5406 ms` / `p99 = 2.6191 ms`; warm `n=1000` `p50 = 1.3687 ms` / `p99 = 2.1446 ms` (`onnxruntime 1.32.0`, 8-core Intel64 Windows 11).
- **Live PostgreSQL 18.0 (`127.0.0.1:54322`, `prahari_api`, forced RLS, `FEATURE_STORE_IMPL="postgres"`)**: Read endpoints (`n=30`) measured `p50 = 8.66–15.16 ms` (`p99 = 14.18–24.63 ms`). Sequential `POST /v1/payments/score` (`n=25`) measured `p50 = 51.334 ms`, `p95 = 63.738 ms`, `p99 = 68.384 ms`.
- **Remaining Gap**: Live **Redis** Lua feature-store latency remains **BLOCKED** due to `DOCKER_OFFLINE`.
