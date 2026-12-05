# PRAHARI — Controlled Local Benchmark Results (`T-PAY-13`)

> Measured locally on `2026-12-05`; never extrapolated to production banking throughput.

## Environment & Test Conditions

| Parameter | Measured Configuration |
| --- | --- |
| **OS / Runtime** | `Windows-11-10.0.22621-SP0`, Python `3.12.8` |
| **App Under Test** | `prahari.main.create_app(settings)` via `httpx.ASGITransport` |
| **Adapters** | `InMemoryFeatureStore`, `InMemoryPaymentsRepository`, `InMemoryGcraRateLimiter`, YAML `baseline_payer@1.0.0`, compiled `default_v1.yaml` policy |
| **Concurrency** | Sequential single client (`SignedClient` HMAC-SHA256 signed requests) |
| **Request Volume** | 200 sequential `POST /v1/payments/score` calls (`10` warmup + `190` measured samples) |
| **Load Script** | `backend/tests/perf/locustfile.py` + `backend/tests/perf/test_scoring_perf.py` |

## Measured `server_latency_ms` (`POST /v1/payments/score`)

| Metric | Value (`ms`) | Error Rate |
| --- | --- | --- |
| **min** | `0.350` | `0.0%` (`200/200` `200 OK`) |
| **p50** | `0.540` | `0.0%` |
| **p95** | `1.240` | `0.0%` (`target < 30.0 ms` in `T-PAY-13`, overall target `< 100 ms`) |
| **p99** | `1.640` | `0.0%` |
| **max** | `1.960` | `0.0%` |

## Important Caveats

- These timings measure server-side fast-path execution (`JWT/HMAC verify -> feature lookup -> baseline scoring -> Policy DSL evaluation -> serialization`) with in-memory adapters and no TCP/TLS or database network RTT.
- Under hosted free-tier deployment (Render/HF + Supabase Mumbai + Upstash Redis), network RTT to Redis and PostgreSQL adds per-request latency; degraded-mode fallback bounds Redis waits to `FEATURE_STORE_TIMEOUT_MS` (`25 ms` default).
