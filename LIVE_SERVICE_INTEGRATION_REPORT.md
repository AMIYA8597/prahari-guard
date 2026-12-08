# PART 6 — Milestone 1: Live Service Integration Report

- **Date**: 2026-12-06 (IST)
- **Live PostgreSQL 18 Integration**: **PASS** (isolated `PostgreSQL 18.0` cluster on `127.0.0.1:54322`)
- **Docker Compose / Redis 7 / Supabase Auth-Edge Container Integration**: **BLOCKED** (`DOCKER_OFFLINE`)

---

## 1. Service-by-Service Verification Status

| Service / Component | Status | Verification Method & Evidence | Notes / External Supabase Dependencies |
| --- | --- | --- | --- |
| **PostgreSQL (`prahari` schema)** | **PASS** | Isolated `PostgreSQL 18.0` started via `initdb.exe` + `postgres.exe` on `127.0.0.1:54322`; all 16 SQL migrations in `supabase/migrations/` applied in order; `set_db_role_passwords.py` configured `prahari_api` and `prahari_worker`; `supabase/seed.sql` loaded 5 tenants + `app_config` | Standalone Windows PG18 lacks `pg_cron` and `pg_net` extensions (skipped 2 extension DDL lines in migration 1 and 3 `cron.schedule()` calls in migration 13). Bootstrapped `extensions`, `anon`, `authenticated`, `service_role`, `vault.decrypted_secrets`, and `supabase_migrations.schema_migrations`. |
| **Backend FastAPI (`create_app`)** | **PASS** | ASGI lifespan startup + `/health/live` (`200 {"status": "ok"}`) + `/health/ready` (`200 {"status": "ready", "components": {"db": "ok", "redis": "skipped"}}`) + clean lifespan `db_engine.dispose()` | Verified DB pool connects as `prahari_api` (non-superuser) and checks `to_regclass('prahari.tenants')`. |
| **Worker Runtime (`WorkerRuntime`)** | **PASS** | `PostgresJobQueueRepository` + `WorkerRuntime.tick_once()` executed cleanly as `prahari_worker` against live PG18 | **Architecture finding**: `settings.py` defines `RUN_INPROCESS_WORKER: bool = True`, but `create_app()` does not spawn a background worker task; workers must run via `uv run poe worker` or `POST /internal/jobs/tick`. |
| **Service Dependency Failure Handling** | **PASS** | Verified `/health/ready` fails closed with `HTTP 503` (`application/problem+json`) when `REDIS_URL` points to unreachable port (`16379`) -> `Redis readiness check failed: TimeoutError`, and when `DATABASE_URL` points to unreachable port (`54399`) -> `Database readiness check failed: ConnectionRefusedError` | Confirms readiness probe enforces fail-closed dependency checks. |
| **Redis 7 (`redis:7-alpine`)** | **BLOCKED** | `DOCKER_OFFLINE` and no local Redis server daemon installed | Live Redis Lua (`features_v1.lua`) and Redis rate-limit/cache paths remain blocked on this host. |
| **Supabase Auth (GoTrue), Storage, Realtime, Edge** | **BLOCKED** | `DOCKER_OFFLINE` (not reproduced locally without `supabase start`) | Auth JWT verification uses `SUPABASE_JWT_SECRET` / JWKS mock in local verification; `pg_cron`+`pg_net` automated ticker requires Supabase or GitHub Actions `.github/workflows/ticker.yml`. |
| **Frontend Container (`web`)** | **BLOCKED** (Docker) / Local `next start` tested in M4/M5 | `docker compose --profile app` blocked by `DOCKER_OFFLINE` | Local `next start` + FastAPI verified in later milestones. |
