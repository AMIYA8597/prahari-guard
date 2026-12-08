# PRAHARI — Part 6 Final Release Certification Report (`Milestone 10`)

- **Release candidate identifier**: `prahari-rc-part6-20261205` (Part 5 baseline + Part 6 verified fixes & evidence)
- **Repository commit**: `8183045c53add45eeebd5e7f1671270b958197fd` (`phase/b13-delivery` + uncommitted Parts 2–6 working tree)
- **Certification Date**: 2026-12-05 (Asia/Kolkata)
- **Reviewer Role**: Independent Principal Verification, DB Reliability, Security & Release Certification Lead

---

## 1. Final Decision

> **Final Disposition**: **`CONDITIONAL GO — Restricted Synthetic Research Demonstration.`**

**Certification Rationale**: Part 6 substantially reduced uncertainty relative to the Part 5 baseline by executing all **26/26** live PostgreSQL integration and RLS tests against an isolated PostgreSQL `18.0` cluster, closing all `3` frontend runtime breaking-major CVEs (`SEC-OPEN-02`, now **`0`** `npm audit --omit=dev` advisories on Next.js `16.5.0` and Zod `4.6.7`), verifying all `12` live end-to-end business workflows (`W1`–`W12`), fixing 4 real production/integration defects uncovered during live execution, proving `pg_dump`/`pg_restore` backup integrity (`5/5` pre-existing + post-restore cryptographic audit chains `ok=True`), and proving non-container clean deployment/restart persistence. However, **unconditional `GO` cannot be granted** because Docker container builds, Compose stack orchestration, and live Redis verification (`2` Redis tests + Redis rate limit / JWT revocation / reconnect) remain **`BLOCKED`** (`DOCKER_OFFLINE`), and Part 6 auditing uncovered **75 CVE entries across 6 packages in `ai/.venv`** (`SEC-OPEN-06`).

---

## 2. Environment & Infrastructure Verified

- **Host Environment**: Windows 11 (`10.0.22621-SP0`), `Intel64 Family 6 Model 158 Stepping 13` (`8` logical CPUs), Python `3.12.8`, `onnxruntime 1.32.0` (`CPUExecutionProvider`), Node.js `v24.18.0`, Playwright Chromium, isolated PostgreSQL `18.0` (`127.0.0.1:54322`).
- **Infrastructure Verified (`PASS`)**:
  - Standalone PostgreSQL `18.0` initialized with `16/16` SQL migrations (`supabase/migrations/*.sql`, skipping `2` `pg_cron`/`pg_net` extension statements and `3` `cron.schedule` statements unavailable without Docker/Supabase CLI), `supabase/seed.sql`, `FORCE ROW LEVEL SECURITY` on 35 tenant tables, append-only triggers on `audit_log`/`*_events`/`payment_decisions`, 4 `SECURITY DEFINER` RPCs (`search_path = ''`), and least-privilege roles (`prahari_api`, `prahari_worker`, `prahari_readonly`).
  - Live Uvicorn ASGI (`backend`), `prahari worker run` & `/internal/jobs/tick` transactional outbox relay, Next.js `16.5.0` BFF/UI (`web`), and `PostgresFeatureStore` / `PostgresTokenRevocationStore` fallbacks.
- **Infrastructure `BLOCKED`**:
  - Docker Engine (`com.docker.service` stopped; WSL2 kernel missing), Docker container image builds (`backend/Dockerfile`, `web/Dockerfile`), `docker compose up`, Supabase CLI Postgres container, and live **Redis** (`DOCKER_OFFLINE`).

---

## 3. Tests Executed & Tests Blocked

| Component / Suite | Command | Executed Outcome | Classification |
| --- | --- | --- | --- |
| **Backend Format / Lint / Type** | `Set-Location backend; uv run poe fmt-check; uv run poe lint; uv run poe type` | `220` files formatted, Ruff clean, `mypy --strict` `143` source files clean | **PASS** |
| **Backend Default + Coverage** | `Set-Location backend; uv run poe cov` (+ domain `--cov=prahari.domain --cov-fail-under=90`) | **`255 passed`**, `32` deselected, **`85.89%` total coverage** (`>=85%`); `prahari.domain` **`93.71%`** (`101` unit/property/security tests, `>=90%`) | **PASS** |
| **Backend Live PG18 + RLS** | `uv run pytest -m "integration or redis" -v` (`:54322`) | **`26 passed`** (PG18 + 4 new M2 boundary tests), **`2 skipped`** (live Redis) | **PASS (PG18) / BLOCKED (Redis)** |
| **Backend 3-Bank E2E & Perf** | `Set-Location backend; uv run poe test-e2e; uv run poe perf` | `3 passed` (E2E scenarios), `1 passed` (`T-PAY-13`) | **PASS** |
| **AI/ML Suite & Eval** | `Set-Location ai; uv run pytest -v; uv run bandit -r . -x ./.venv,./tests -q` | **`41 passed`**, Bandit clean | **PASS** |
| **Frontend Check, Build & E2E** | `Set-Location web; npm run check; npm run build; npm run test:e2e` | `0` TS/ESLint issues, `28/28` Vitest, `28/28` static (+`9` dynamic) build routes, **`6/6` Playwright Chromium** + Axe | **PASS** |
| **Live Full-Stack `W1`–`W12` + UI** | `scratch/run_m5_live_workflows.py` + `scratch/run_m5_ui_and_onnx.py` | All `12` workflows, `/internal/jobs/tick`, dead job (`DEAD`), `verify_audit()` (`18` entries), Chromium UI (`errors=[]`) | **PASS** |
| **Live Security & AI Controls** | `scratch/m6_live_security_checks.py` + `scratch/m6_ai_security.py` + `pytest backend/tests/security` | JWT/HMAC/CSRF/CORS/Headers/RBAC/SoD/`429`/Idem `409`/SQLi-XSS OK; AI firewall `1.0` & ONNX SHA-256 tamper rejected; `25/25` security+trace domain tests passed | **PASS** |
| **Tests Blocked (`2` Redis + Containers)** | `test_t_feat_03_differential_memory_postgres_redis`, `test_t_feat_05_live_redis_lua_full_schema_nulls`, Docker build/Compose | Blocked by `DOCKER_OFFLINE` | **BLOCKED** |

---

## 4. Security Findings & Dependency Remediation

- **Fixed in Part 6**:
  1. **Hold First-Approver Maker-Checker Bypass (`domain/holds.py`)**: `_matches_actor_user` now matches both raw UUIDs and `"user:<uuid>"` stored in `proposed_by` (Nodal self-approval live blocked with `422`).
  2. **Outbox/Jobs `ON CONFLICT` Partial Index (`workers_repo.py`)**: Replaced bound `status IN (...)` predicate with literal `_JOBS_DEDUPE_WHERE` matching `jobs_dedupe_active`.
  3. **Cross-Bank Trace Worker Privilege & RLS (`internal_jobs.py` & `trace_repo.py`)**: Isolated `worker_engine` repos inside `get_worker_runtime()` and scoped `complaints` inside `network_tx`.
  4. **BFF Readiness Proxy (`web/src/app/api/proxy/[...path]/route.ts`)**: Permitted authenticated `GET`/`HEAD` `/health/ready`.
  5. **Consortium Least-Privilege & Schema Test Parity (`consortium_repo.py`, `test_schema_and_rls.py`)**: Removed unsupported `DELETE` under least-privilege roles and added `evidence_files` to RLS checks.
- **Dependency Remediation (`FINAL_DEPENDENCY_AUDIT.md`)**:
  - **Closed (`SEC-OPEN-02`)**: Upgraded `next` (`15.5.29 -> 16.5.0`), `eslint-config-next` (`15.5.29 -> 16.5.0`), and `zod` (`3.25.76 -> 4.6.7`). `web` `npm audit --omit=dev` now reports **`0` vulnerabilities** (`3` dev-only `vitest@3.2.7` advisories remain, unshipped in production builds).
  - **Backend**: `uv run pip-audit` reported **`0` vulnerabilities**; `uv run bandit -r src -q` clean.
  - **New Finding (`SEC-OPEN-06`)**: Auditing `ai/.venv` (`196` distributions) found **`75` CVE entries across `6` packages** (`mlflow 3.2.0`, `langchain-core 1.1.0`, `langgraph-checkpoint 3.0.1`, `langgraph-sdk 0.3.15`, `langsmith 0.4.52`, `pyarrow 21.0.0`). Default `backend/.venv` does not bundle/load these dependencies.
- **Secrets & SBOM (`FINAL_SUPPLY_CHAIN_REPORT.md`)**: `gitleaks git` clean across `17` commits (`2.42 MB`); working-tree `gitleaks dir` surfaced `3` verified test-fixture/field-name false positives (`0` real secrets). Regenerated CycloneDX SBOM at [part6_sbom.cdx.json](file:///d:/work/prahari-Guard/evidence/part6_sbom.cdx.json) (`1,148` components vs `1,131` in Part 5).

---

## 5. Performance Results

- **CPU ONNX Inference (`m7_onnx_bench.py`)**: Cold provider init `192.41 ms`, first call `3.787 ms`; warm `n=250` `p50=1.5406 ms` / `p99=2.6191 ms`; warm `n=1000` `p50=1.3687 ms` / `p99=2.1446 ms` (target `<=100 ms`).
- **Loopback In-Memory HTTP & Locust (`evidence/part6_*`)**: 7 endpoints `p50=2.050–3.625 ms`, `p99=4.723–6.914 ms` (`5/7` exceeded Part 5's `4.8 ms` mark on localhost jitter); Locust `588/588` OK (`66.48 req/s`, `p50=240 ms`, `p99=520 ms`).
- **Live PG18 (`127.0.0.1:54322`, RLS + `PostgresFeatureStore`)**: Read endpoints `p99=14.182–24.631 ms`; sequential `POST /v1/payments/score` (`n=25`) `p50=51.334 ms`, `p99=68.384 ms`; `20` concurrent writes `20/20` OK in `1,659.58 ms` wall time. `EXPLAIN (ANALYZE, BUFFERS)` verified Partitioned Index Scans (`payment_decisions`, `transactions`) and Index Scans (`alerts`, `audit_log`), noting small-table `Seq Scan` on `holds` (`34` rows) and `traces` (`16` rows).

---

## 6. Recovery & Deployment Results

- **Backup & Restore (`PART6_RECOVERY_VERIFICATION.md`)**: `pg_dump -Fc` (`401,473` bytes, `484.96 ms`) restored cleanly (`0` errors, `1,594.2 ms`) into `prahari_restore_test`. All `5/5` pre-existing tenants + post-restore workflow passed cryptographic `verify_audit()` (`ok=True`).
- **Failure Recovery Drills**: Verified DB outage (`/health/ready` `503`), Redis timeout degradation (`ResilientFeatureStore` -> `PostgresFeatureStore`), worker crashed-lease reclamation (`reclaimed_leases=1` -> `SUCCEEDED`), transactional migration rollback (`NULL`), missing/tampered ONNX failover (`baseline_payer@1.0.0`), and LLM-less deterministic draft synthesis (`prahari-grounded-fallback-v1`).
- **Clean Non-Container Deployment (`PART6_DEPLOYMENT_REPRODUCIBILITY.md`)**: Fresh DB `prahari_clean_deploy` (`16` migrations + `seed.sql`) + `gen_keys.py` + `prahari worker tick/run` + Uvicorn + Next.js `16.5.0` booted cleanly, persisted case across shutdown/restart (`200 OK`), and passed `verify-audit --tenant PRBA` (`audit_ok=true checked=1`). Documented gaps: `DEPLOYMENT_GUIDE.md` cites `supabase/config.toml` vs repo `supabase/config.jsonc`; `RUN_INPROCESS_WORKER` unused in `main.py`; `backend/.venv` lacks `numpy`/`onnxruntime`/`langgraph`; `payer-lgbm-v1` manifest `approval_state` is `CALIBRATED`; `web/` lacks `.dockerignore`.

---

## 7. Remaining Risks & Release Restrictions

### Remaining Risks
- **`SEC-OPEN-01` (Redis Scope)**: Live Redis feature-store Lua scripts, Redis JWT revocation, Redis rate limiting, and Redis live reconnection remain `BLOCKED` (`DOCKER_OFFLINE`).
- **`SEC-OPEN-06` (`ai/.venv`)**: Unremediated `mlflow`/`langchain-core`/`langgraph-*`/`langsmith`/`pyarrow` CVEs in offline AI environment.
- **`SEC-OPEN-03/04/05`**: Networked `clamd` AV scanner absent locally; base64 `.env` symmetric keys in place of Vault/KMS; HTTP localhost lacks TLS/WAF/external DAST and Supabase TOTP `aal2` enforcement (`ENV=prod` only).
- **Container Runtime (`DOCKER_OFFLINE`)**: `backend/Dockerfile`, `web/Dockerfile`, and `docker-compose.yml` unbuilt/unexecuted on this host.

### Release Restrictions
1. **Permitted Use**: Restricted to **synthetic research demonstrations and standalone PostgreSQL `18.0` + Next.js `16.5.0` local verification** using clearly fictional bank codes (`PRBA`, `PRBB`, ...) and synthetic personas.
2. **Prohibited Use**: **No** live banking integrations, **no** production/real customer PII ingestion, **no** automated/unreviewed hold execution (AI outputs remain strictly advisory), and **no** containerized staging/production rollout until live Docker + Redis CI verification (`2/2` Redis tests), `SEC-OPEN-06`, and `SEC-OPEN-03/04/05` controls are closed.
