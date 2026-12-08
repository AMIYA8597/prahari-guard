# PART 6 — Execution Log

This log records exact commands, environments, outcomes, and classifications (`PASS`, `FAIL`, `BLOCKED`, `NOT RUN`, `NOT APPLICABLE`) across all Part 6 milestones.

---

## Milestone 0 — Independent Baseline and Evidence Audit

- **Timestamp**: 2026-12-06 01:26–01:32 IST
- **Host**: Windows 11, PowerShell 5.1, working directory `d:\work\prahari-Guard`
- **Status**: **PASS**

| Step | Command Executed | Result | Classification | Notes |
| --- | --- | --- | --- | --- |
| M0-1 | `git status; git log -n 5 --oneline` | Branch `phase/b13-delivery`, HEAD `8183045`, uncommitted Part 2–5 changes present | **PASS** | Working tree preserved intact |
| M0-2 | Read Part 5 reports (`FINAL_PROJECT_REPORT.md`, `RELEASE_READINESS_STATUS.md`, `FINAL_SECURITY_REGRESSION_REPORT.md`, `OPEN_SECURITY_RISKS.md`, `E2E_TEST_REPORT.md`, `RESILIENCE_TEST_REPORT.md`, `LOAD_TEST_REPORT.md`, `PERFORMANCE_BASELINE.md`, `ML_EVALUATION_REPORT.md`, `DEPLOYMENT_GUIDE.md`) | All 10 documents present and inspected | **PASS** | Discrepancy noted: `DEPLOYMENT_GUIDE.md` cites `supabase/config.toml` vs `supabase/config.jsonc` |
| M0-3 | Read raw evidence & configs (`evidence/*.json`, `evidence/locust_scoring_stats.csv`, `docker-compose.yml`, `backend/Dockerfile`, `web/Dockerfile`, `.github/workflows/ci.yml`, `backend/pyproject.toml`, `ai/pyproject.toml`, `web/package.json`) | Verified metrics and CI definitions | **PASS** | `evidence/final_verification_summary.json` (`2026-12-06 00:15:23`) post-dates final code edit (`00:00:26`) |
| M0-4 | `Push-Location backend; uv run pytest --collect-only -q` (and `-m "integration or api"`, `-m "redis"`, `-m "e2e"`, `-m "perf"`) | `254` default, `55` (`23` integration + `32` api), `2` redis (`1` overlap), `3` e2e, `1` perf; total `282` | **PASS** | Identified `test_t_feat_05` (`redis`-only) omitted by `poe test-int` |
| M0-5 | `Push-Location ai; uv run pytest --collect-only -q`; `Push-Location web; npx vitest list` | `41` AI tests collected; `28` Vitest tests listed across `6` files | **PASS** | Matches Part 5 reported counts |
| M0-6 | Python audit of `docs/openapi.json`, `evidence/sbom.cdx.json`, `docs/sbom.cdx.json`, `web/.next/app-path-routes-manifest.json`, and file `mtime`s | OpenAPI: `89` paths, `99` ops, `177` schemas; SBOM: `1131` components; Next manifest: `37` route entries; `backend/src`: `143` `.py`, `backend/tests`: `76` `.py` | **PASS** | Stale duplicate `docs/sbom.cdx.json` (`22:07:40`) noted; integration tests in `backend/tests/integration/` predate migration 16 |

---

## Milestone 1 — Live Infrastructure and Docker Verification

- **Timestamp**: 2026-12-06 01:31–01:37 IST
- **Status**: **BLOCKED (Docker/Redis) / PASS (Live Native PostgreSQL 18 + Backend + Worker)**

| Step | Command Executed | Result | Classification | Notes |
| --- | --- | --- | --- | --- |
| M1-1 | `docker --version; docker compose version; Get-Service *docker*; docker info; wsl --status` | CLI `29.7.2` / Compose `v5.3.1`; `com.docker.service` Stopped; `docker info` pipe not found; WSL2 kernel not found | **BLOCKED** | Docker daemon & WSL2 cannot run without elevation/kernel |
| M1-2 | `Start-Service com.docker.service` | `Cannot open com.docker.service service on computer '.'` | **BLOCKED** | Host elevation required |
| M1-3 | `Get-PSDrive -PSProvider FileSystem` | `C:` `39.13 GB` free, `D:` `34.20 GB` free | **PASS** | Disk space sufficient |
| M1-4 | `docker compose --profile app build` / `docker build` | Not runnable with stopped Docker daemon | **BLOCKED** | Static inspection found missing `web/.dockerignore` and `127.0.0.1` DB host assumption in `docker-compose.yml` |
| M1-5 | `initdb.exe` + `postgres.exe -D .../scratch/pg18_prahari` (port `54322`) | `PostgreSQL 18.0 on x86_64-windows` started and accepting connections | **PASS** | Isolated user-space cluster; host port `5432` untouched |
| M1-6 | `apply_migrations_pg18.py`, `set_db_role_passwords.py`, `psql -f supabase/seed.sql` | All 16 migrations applied (`5` Supabase `pg_cron`/`pg_net` statements skipped with bootstrap schemas); roles set; `5` tenants + `1` `app_config` seeded | **PASS** | `pg_cron`/`pg_net` require Supabase Docker/cloud |
| M1-7 | `verify_m1_runtime.py` | `/health/live` 200; `/health/ready` 200 (`db: ok`, `redis: skipped`); `WorkerRuntime.tick_once()` succeeded; unreachable Redis & DB returned `503` | **PASS** | Identified unused `RUN_INPROCESS_WORKER` setting in `main.py` |

---

## Milestone 2 — PostgreSQL, Redis and Live Database Integration

- **Timestamp**: 2026-12-06 01:37–01:49 IST
- **Status**: **PASS (26/26 Live PostgreSQL Integration Tests) / BLOCKED (2 Live Redis Tests due to `DOCKER_OFFLINE`)**

| Step | Command Executed | Result | Classification | Notes |
| --- | --- | --- | --- | --- |
| M2-1 | `uv run pytest -m "integration or redis" -v` (initial unedited baseline run) | `14 passed, 7 failed, 1 error, 2 skipped` | **FAIL** (Initial) | Exposed 2 real repo bugs (`workers_repo.py` partial index `ON CONFLICT`, `consortium_repo.py` `DELETE` grant), `_SA_TYPE_MAP` `BigInteger` subclass bug, missing `integration_db_url`, and stale test SQL |
| M2-2 | Fixed `workers_repo.py`, `consortium_repo.py`, `test_schema_and_rls.py` (`evidence_files` + `_SA_TYPE_MAP`), `conftest.py`, `db_rows.py`, and integration test setup SQL; added `test_m2_db_boundaries.py` | Clean diffs; `ruff` & `mypy --strict` (`143` files) clean | **PASS** | Zero security controls weakened; repos run as non-superuser `prahari_api`/`prahari_worker` |
| M2-3 | `uv run pytest -m "integration or redis" -v` (final M2 run against live PG18) | `26 passed, 2 skipped` (`26/26` Postgres passed; `2` Redis skipped) | **PASS** (PG18) / **BLOCKED** (Redis) | Redis tests (`test_t_feat_03`, `test_t_feat_05`) blocked by `DOCKER_OFFLINE` |
| M2-4 | `psql` inspection of `information_schema.views` & `pg_proc` | `0` views (`N/A`); all 4 `SECURITY DEFINER` funcs pin `search_path=""` | **PASS** | Verified least-privilege DB posture |

---

## Milestone 3 — Frontend Dependency Advisory Remediation

- **Timestamp**: 2026-12-06 01:49–01:54 IST (`19:45–19:53` system clock notice)
- **Status**: **PASS (`npm audit --omit=dev`: 0 vulnerabilities)**

| Step | Command Executed | Result | Classification | Notes |
| --- | --- | --- | --- | --- |
| M3-1 | `npm audit --omit=dev; npm audit; npm ls next postcss zod` | Prod: `3` (`next`/`postcss` bundled `8.4.31`, `zod` `3.25.76`); All: `6` (includes dev `vitest`/`tinypool`) | **PASS** | Exact GHSAs and paths recorded |
| M3-2 | `npm install zod@4.6.7` + TypeScript compatibility updates (`contracts.ts`, `client.ts`, `fund-tracing`, `holds`) | `npm run check` (`28/28`) + `npm run build` (`29/29`) passed | **PASS** | Resolved `GHSA-mrhx-c7xc-m3w5` |
| M3-3 | `npm install next@16.5.0 eslint-config-next@16.5.0` + `eslint.config.mjs` flat config + `proxy.ts` + React 19 lint fixes | `tsc` 0 errors, `eslint --max-warnings=0` 0 warnings, `vitest` `28/28`, `next build` clean, `playwright` `6/6` (`29.2s`), `npm audit --omit=dev` **0 vulns** | **PASS** | Resolved `postcss`/`next` advisories (`GHSA-qx2v-qp2m-jg93`, `GHSA-6g55-p6wh-862q`, `GHSA-fxqj-rqcc-2cmp`, `GHSA-r28c-9q8g-f849`); 3 dev-only `vitest` advisories bounded as dev-only |

---

## Milestone 4 — Full Backend, AI/ML, and Frontend Regression

- **Timestamp**: 2026-12-06 (`19:53–19:58` system clock)
- **Status**: **PASS (Backend/AI/Frontend/PG18) / BLOCKED (2 Live Redis Tests)**

| Step | Command Executed | Result | Classification | Notes |
| --- | --- | --- | --- | --- |
| M4-1 | `Set-Location backend; uv run poe fmt-check; uv run poe lint; uv run poe type; uv run poe sec` | `220` formatted, ruff clean, `143` mypy strict clean, `bandit` `0`, `pip-audit` `0` | **PASS** | Re-verified post-M2 fixes |
| M4-2 | `Set-Location backend; uv run poe cov; uv run poe test-e2e; uv run poe perf` | `254` default (`85.87%` overall, `94.10%` domain), `3` E2E, `1` perf passed | **PASS** | Coverage gates satisfied |
| M4-3 | `Set-Location backend; uv run pytest -m "integration or redis" -v` (live PG18) | `26 passed, 2 skipped` (`12.23s`) | **PASS** (PG18) / **BLOCKED** (Redis) | Live PG18 verified |
| M4-4 | `Set-Location ai; uv run ruff check .; uv run bandit -r . -x ./.venv,./tests -q; uv run pytest -v` + SHA-256 check | Ruff/Bandit clean; `41/41` passed (`131.29s`); all manifest SHA-256 hashes match | **PASS** | Full ML/RAG/Investigator parity |
| M4-5 | `Set-Location web; npm run gen:api; npm run typecheck` (+ M3 `check`, `build`, `test:e2e`, `npm audit --omit=dev`) | `0` tsc/eslint errors, `28/28` Vitest, `6/6` Playwright, `0` prod vulns | **PASS** | `openapi.d.ts` synced with `89` paths, `99` ops, `177` schemas |
| M5-1 | `backend\.venv\Scripts\python.exe scratch\run_m5_live_workflows.py` (against PG18 `:54322`, FastAPI `:8025`, Next 16 `:3025`) | All 12 workflows (`W1`–`W12`) + `/internal/jobs/tick` (`7/7` succeeded) + dead-job handling + `verify_audit()` (`18` entries, `ok=True`) | **PASS** | Uncovered & fixed 3 DB/security bugs (`workers_repo` partial index literal, `internal_jobs`/`trace_repo` worker RLS role isolation, `domain/holds.py` `user:` self-approval bypass); ONNX fell back to YAML (`ModuleNotFoundError: numpy`) |
| M5-2 | `Set-Location web; npm run check; npm run build; python scratch\run_m5_ui_and_onnx.py` | Chromium UI clean (`errors: []`, `badResponses: []`); `web` build & `28/28` Vitest pass; ONNX loads with `ai/.venv` + `require_approved=False` (`score=0.005464`) | **PASS** | Fixed `/api/proxy/health/ready` GET allowlist; documented `CALIBRATED` manifest status blocking `require_approved=True` |
| M5-3 | `Set-Location backend; uv run poe check` | `220` files formatted, `ruff` clean, `mypy --strict` `143` files clean, `255` passed, `32` deselected | **PASS** | Regression unit test added (`test_hold_maker_checker_blocks_user_prefixed_actor_id`) |
| M6-1 | `Set-Location backend; uv run bandit -r src -q; uv run pip-audit` & `Set-Location ai; uv run --no-sync bandit -r . -x ./.venv,./tests -q` | Backend Bandit `0`, Backend `pip-audit` `0`; AI Bandit `0` | **PASS** | — |
| M6-2 | `backend\.venv\Scripts\python.exe scratch\m6_supply_audit.py` (`pip-audit` on `196` `ai/.venv` dists + CycloneDX SBOM diff) | AI `pip-audit`: **`75` CVEs across `6` packages** (`mlflow`, `langchain-core`, `langgraph-*`, `langsmith`, `pyarrow`); SBOM `1131 -> 1148` | **FAIL (AI audit) / PASS (SBOM)** | Offline `ai/.venv` was omitted from Part 5 `pip-audit`; logged as `SEC-OPEN-06` (`evidence/part6_sbom.cdx.json`) |
| M6-3 | `gitleaks git --verbose`; `gitleaks dir <src_dirs> --config .gitleaks.toml`; `Set-Location web; npm audit --omit=dev; npm audit` | `gitleaks git`: `0` across `17` commits; `gitleaks dir`: `3` test/UI false positives; `npm audit --omit=dev`: **`0` vulns**; `npm audit`: `3` dev-only (`vitest`) | **PASS** | Zero real secrets; `SEC-OPEN-02` closed for runtime deps |
| M6-4 | `scratch\m6_live_security_checks.py` + `scratch\m6_ai_security.py` + `pytest backend\tests\security backend\tests\unit\test_trace_domain.py` | Live Auth/HMAC/BFF-CSRF/CORS/Headers/RBAC/`429` (`15` throttled)/Idem `409`/SQLi-XSS OK; AI firewall `1.0` & ONNX SHA-256 tamper rejected; `25/25` tests pass | **PASS** | Live verification against PG18 `:54322`, FastAPI `:8027`, Next 16 `:3027` |
| M7-1 | `ai\.venv\Scripts\python.exe scratch\m7_onnx_bench.py` | Cold init `192.41 ms` (`1st=3.787 ms`); warm `n=250` `p50=1.5406`, `p99=2.6191 ms`; `n=1000` `p50=1.3687`, `p99=2.1446 ms` | **PASS** | `onnxruntime 1.32.0`, 8 CPU threads, Win11 |
| M7-2 | `backend\.venv\Scripts\python.exe scratch\m7_run_load_test.py` (`evidence/part6_*`) | 7 GET endpoints `p99` `4.723–6.914 ms`; Locust `588/588` OK (`66.48 req/s`, `p50=240 ms`, `p99=520 ms`) | **PASS** | Part 5 originals preserved; Redis remains `BLOCKED` |
| M7-3 | `backend\.venv\Scripts\python.exe scratch\m7_pg18_perf_explain.py` | Live PG18 `POST /v1/payments/score` (`n=25`) `p50=51.33 ms`, `p99=68.38 ms`; `20/20` concurrent OK (`1,659.58 ms` wall); `EXPLAIN` plans verified | **PASS** | Partition index scans verified on `payment_decisions`/`transactions`; `holds`/`traces` small-table `Seq Scan` noted |
| M8-1 | `backend\.venv\Scripts\python.exe scratch\m8_recovery_verify.py` (`pg_dump` -> `pg_restore` -> workflow & 6 drills) | `pg_dump` `401,473 B` (`485 ms`), `pg_restore` exit `0` (`1,594 ms`); 5 pre-existing + post-restore audit chains `ok=True`; lease reclaim `1`; migration rollback clean; DB `503`, Redis fallback, ONNX & AI fallbacks OK | **PASS** | Live PG18 cluster `:54322`; Redis live reconnect remains `BLOCKED` by `DOCKER_OFFLINE` |
| M9-1 | `backend\.venv\Scripts\python.exe scratch\m9_clean_deploy.py` (clean `prahari_clean_deploy` DB + migrations + `seed.sql` + `gen_keys.py` + CLI + Uvicorn + Worker + Next 16 + restart) | `16` migrations applied; health `200`; case persisted across shutdown/restart (`200`); `verify-audit --tenant PRBA` `audit_ok=true checked=1` | **PASS (Standalone) / BLOCKED (Docker/Compose)** | Documented `config.jsonc`, `RUN_INPROCESS_WORKER`, `web/.dockerignore`, and `backend/.venv` AI optional deps gaps |
| M10-1 | Post-edit verification: `poe fmt-check/lint/type`, `poe cov`, `pytest -m "integration or redis"`, `poe test-e2e`, `poe perf`, `web` `npm run test:e2e` | `220` fmt / `143` mypy clean; **`255/255` (`85.89%` cov)**; **`26/26` PG18 + `2` Redis skipped**; `3/3` E2E; `1/1` perf; **`6/6` Playwright Chromium** | **PASS (Standalone/PG18/Web) / BLOCKED (Docker/Redis)** | Final certification issued in `PART6_FINAL_RELEASE_CERTIFICATION_REPORT.md` |
