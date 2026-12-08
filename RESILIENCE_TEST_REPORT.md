# PRAHARI Resilience Test Report

- **Date**: 2026-12-05
- **Test Modules Executed**:
  - `backend/tests/unit/test_resilience_and_observability.py` (`3 passed`)
  - `backend/tests/unit/test_transaction_concurrency.py` (`3 passed`)
  - `backend/tests/unit/test_workers_and_webhooks.py` (`5 passed`)
  - `backend/tests/unit/test_ai_payer_bridge.py` (`2 passed`)

---

## 1. Verified Resilience Scenarios

| Test Case | Failure Injected / Scenario | Verified System Behavior | Outcome |
| --- | --- | --- | --- |
| `test_scoring_degrades_gracefully_when_feature_store_times_out` | Primary `FeatureStore.read_scoring_features` raises `TimeoutError` inside `ResilientFeatureStore(timeout_ms=25)` | Logs `feature_store_primary_failed`, increments `prahari_feature_store_errors_total`, falls back cleanly, returns **HTTP 200** with `"degraded": true` and bounded `payer_risk.score` in `[0.0, 1.0]`. | **PASS** |
| `test_ai_payer_bridge_falls_back_cleanly_when_manifest_missing` | Missing ONNX manifest path (`nonexistent.json`) configured for `PAYER_MODEL_PROVIDER=onnx` | Fail-closed fallback instantiates YAML `BaselinePayerModel` without crashing request startup or scoring pipeline. | **PASS** |
| `test_request_id_correlation_metrics_and_expired_jwt_rejection` | Expired JWT (`exp = now - 5m`), custom `X-Request-Id`, authenticated `/metrics` scrape | Returns `HTTP 401` (`application/problem+json`) for expired JWT; echoes `X-Request-Id: req-corr-001` on `/health/live`; `/metrics` serves Prometheus metrics only with valid `METRICS_TOKEN`. | **PASS** |
| `test_case_assign_optimistic_lock_and_hold_maker_checker` | Concurrent case assignment with stale `version` + maker-checker violation (`approve_hold` by proposer) | Stale version raises `ConflictError` (HTTP 409); same-actor hold approval raises `SopViolationError` cleanly. | **PASS** |
| `test_worker_claim_exclusivity_and_dead_letter_bounds` | Multiple workers claiming jobs + retry exhaustion past max attempts | `claim_jobs` claims exclusivity; exhausted jobs transition to `JobStatus.DEAD` rather than looping infinitely. | **PASS** |
| `test_evidence_quarantine_blocks_unscanned_and_infected_downloads` | Download attempt on `QUARANTINED` or `INFECTED` evidence file | Download strictly blocked; succeeds only after scanner status marks object `CLEAN` (`APPROVED`). | **PASS** |

---

## 2. Unverified Live-Infrastructure Resilience Scenarios (`NOT_RUN_ENV`)

- Live Postgres process kill / mid-transaction reconnect behavior, `FOR UPDATE SKIP LOCKED` multi-connection DB locking under concurrent containers, and Redis container stop/restart during active traffic are **not executed** in this workspace because local Docker Desktop (`com.docker.service`) is stopped (`NOT_RUN_ENV (DOCKER_OFFLINE)`).
