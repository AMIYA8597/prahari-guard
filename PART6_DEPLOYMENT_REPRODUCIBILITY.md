# PRAHARI — Part 6 Clean-Environment Deployment Reproducibility (`Milestone 9`)

**Verification Date**: 2026-12-05 (Asia/Kolkata)
**Reference Guide Audited**: `DEPLOYMENT_GUIDE.md`

---

## 1. Clean-Environment Verification Summary

| Deployment Path | Scope Exercised | Classification | Measured Outcome (`scratch/m9_results.json`) |
| --- | --- | --- | --- |
| **Non-Container Clean Provisioning** (`scratch/m9_clean_deploy.py`) | Fresh `prahari_clean_deploy` PG18 DB -> bootstrap Supabase roles/schemas -> `16/16` SQL migrations + `supabase/seed.sql` -> `backend/scripts/gen_keys.py` fresh keys -> `prahari worker tick` & `verify-audit` -> Uvicorn + `prahari worker run` + Next.js `16.5.0` -> `/health/live`, `/health/ready`, BFF login, case creation -> clean terminate -> restart -> post-restart fetch & audit verify -> DB drop | **PASS** | `16` migrations applied; `/health/live` `200`; `/health/ready` `200` (`db: ok, redis: skipped`); created persistent case `01a246bf-aab1-7500-a25e-a10ab659750e`; post-restart fetch returned **`200`**; post-restart `prahari verify-audit --tenant PRBA` returned **`audit_ok=true checked=1`**. |
| **Containerized Compose / Supabase CLI Stack** (`docker-compose.yml`, `backend/Dockerfile`, `web/Dockerfile`) | `docker build`, `docker compose up`, local `supabase start`, Redis container | **BLOCKED** | Blocked on host by `DOCKER_OFFLINE` (`com.docker.service` stopped without elevation; WSL2 kernel missing). |

---

## 2. Clean-Environment Exact Step Verification

1. **Database Bootstrap & Migrations**: Created blank database `prahari_clean_deploy` (`TEMPLATE template0`), bootstrapped `extensions`, `anon`, `authenticated`, `service_role`, `vault.decrypted_secrets`, `supabase_migrations.schema_migrations`, applied all `16` files in `supabase/migrations/*.sql` cleanly (skipping only 2 `CREATE EXTENSION pg_cron`/`pg_net` lines and 3 `cron.schedule` lines absent in standalone PG18), and loaded `supabase/seed.sql` without errors.
2. **Secret Generation**: Executed `backend/scripts/gen_keys.py` yielding fresh 32-byte base64 keys for `PII_ENCRYPTION_KEYS`, `BLIND_INDEX_KEY`, `CONSORTIUM_HMAC_KEYS`, `API_KEY_PEPPER`, `CURSOR_SIGNING_KEY`, `TICK_SECRET`, and `METRICS_TOKEN`.
3. **CLI & Background Worker Startup**: Executed `prahari worker tick` (`tick relayed=0 claimed=0 succeeded=0`) and `prahari verify-audit` (`audit_ok=true checked=0`) using generated environment configuration.
4. **Full Three-Process Stack Startup & Restart Persistence**: Booted `uvicorn prahari.main:create_app --factory` (`:8033`), `prahari worker run`, and `next start` (`:3033`) concurrently. Authenticated through Next.js BFF (`/api/auth/session`) into seeded tenant `PRBA`, created persistent case (`201`), terminated all 3 processes, restarted stack cleanly against the same DB, and verified the persisted case via BFF (`200`) and tenant audit hash-chain (`audit_ok=true checked=1`).

---

## 3. Documented Deployment Gaps & Guide Discrepancies Found

| Item | Finding | Impact |
| --- | --- | --- |
| **1. `supabase/config.jsonc` vs `config.toml`** | `DEPLOYMENT_GUIDE.md` references `supabase/config.toml`; repository contains `supabase/config.jsonc`. | Documentation mismatch; update `DEPLOYMENT_GUIDE.md` before handoff. |
| **2. Unused `RUN_INPROCESS_WORKER` Flag** | `settings.py` defines `RUN_INPROCESS_WORKER: bool = True`, which is never read in `main.py`. Workers only run via external `prahari worker run` or `/internal/jobs/tick`. | Operators expecting in-process background tasks with only `uvicorn` would see queued traces/outbox sit idle unless `/internal/jobs/tick` or `prahari worker run` is explicitly scheduled/started. |
| **3. `docker-compose.yml` Missing DB Service** | `docker-compose.yml` starts Redis/API/worker/web assuming Supabase Postgres is already running on host `127.0.0.1:54322`; standalone Compose requires external DB or Supabase CLI. | Documented in `LIVE_SERVICE_INTEGRATION_REPORT.md` & `DEPLOYMENT_GUIDE.md`. |
| **4. ONNX / LangGraph Dependencies Outside `backend/.venv`** | `backend/pyproject.toml` does not declare `numpy`, `onnxruntime`, or `langgraph`, and `payer-lgbm-v1.manifest.json` has `approval_state: "CALIBRATED"`. | Standalone backend deployments fall back safely to `baseline_payer@1.0.0` + deterministic drafter even when `PAYER_MODEL_PROVIDER="onnx"`. |
| **5. `web/Dockerfile` Optimization Gap** | `web/` lacks `.dockerignore` and `web/Dockerfile` does not prune devDependencies (`npm prune --omit=dev`). | Image size bloat + shipping `vitest` dev files inside build context/image unless pruned. |
