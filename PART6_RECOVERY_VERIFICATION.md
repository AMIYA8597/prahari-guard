# PRAHARI — Part 6 Backup, Restore & Failure Recovery Verification (`Milestone 8`)

**Verification Date**: 2026-12-05 (Asia/Kolkata)
**Script**: `scratch/m8_recovery_verify.py` against live PostgreSQL `18.0` (`127.0.0.1:54322`) and FastAPI (`127.0.0.1:8031`).

---

## 1. Live `pg_dump` & `pg_restore` Verification (`prahari_restore_test`)

| Step | Command / Operation | Measured Outcome | Classification |
| --- | --- | --- | --- |
| **1. Dump** | `pg_dump.exe -h 127.0.0.1 -p 54322 -U postgres -Fc -d postgres -f m8_prahari_backup.dump` | Exit `0`, **`401,473` bytes**, **`484.96 ms`** | **PASS** |
| **2. Fresh Target DB & Restore** | `CREATE DATABASE prahari_restore_test TEMPLATE template0` -> `pg_restore.exe -d prahari_restore_test --no-owner m8_prahari_backup.dump` | Exit `0`, **`1,594.2 ms`**, `stderr=""` (preserves schemas, partitions, RLS policies, triggers, functions, and least-privilege grants) | **PASS** |
| **3. Pre-Restore Audit Integrity** | `PostgresInvestigatorRepository.verify_audit()` on 5 restored tenants | `5/5` existing tenants verified **`ok=True`** | **PASS** |
| **4. Post-Restore Live Stack Workflow** | FastAPI (`:8031`) -> `prahari_restore_test` (`prahari_api`): customer/account onboarding, `/v1/payments/score`, and `verify_audit()` | `200 OK` (`action="ALLOW"`), new `audit_log` hash chain verified **`ok=True`** (`checked=1`) | **PASS** |
| **5. Cleanup** | `DROP DATABASE IF EXISTS prahari_restore_test` | Target cleanups completed | **PASS** |

*Note on Backup Scheduling*: Local PG18 omitted `pg_cron`/`pg_net` Supabase extensions (`DOCKER_OFFLINE`); automated scheduled logical backups (`WAL`/`pg_dump`) remain managed-platform (Supabase) responsibilities documented in `docs/runbooks/restore.md` and `RECOVERY_PROCEDURES.md`.

---

## 2. Failure & Degradation Drills

| Scenario | Test Mechanism | Measured Behavior | Classification |
| --- | --- | --- | --- |
| **Database Unavailability** | Pointed `create_app()` at unreachable Postgres port (`127.0.0.1:59999`) | `GET /health/ready` returned **`503 Service Unavailable`** (fail-closed) | **PASS** |
| **Redis Unavailability** | `ResilientFeatureStore(primary=RedisFeatureStore(redis://127.0.0.1:6399/0), fallback=PostgresFeatureStore(...), timeout_ms=100)` | Logged `feature_store_primary_failed` (`TimeoutError`), fell back cleanly to Postgres (`resilient_fs_redis_down_fallback_ok=True`) | **PASS** (Fallback; live Redis recovery reconnect remains `BLOCKED` by `DOCKER_OFFLINE`) |
| **Worker Crash / Lease Expiration** | Inserted `RUNNING` job (`policy.audit.sync`) with `locked_by='crashed-worker-pod'` and `locked_until = now - 5m`; ran `WorkerRuntime.tick_once()` | Reclaimed **`reclaimed_leases=1`**, re-executed job to **`SUCCEEDED`** | **PASS** |
| **Failed Migration Rollback** | Executed transactional SQL block creating `prahari.m8_should_rollback` followed by invalid SQL inside `conn.begin()` | Exception caught; `SELECT to_regclass('prahari.m8_should_rollback')` returned **`NULL`** (atomic rollback confirmed) | **PASS** |
| **Missing / Corrupted ONNX Artifact** | `AiPayerModelBridge` with nonexistent manifest (`m8`) & tampered SHA-256 bytes (`m6`) | `is_onnx_active=False`; scored via deterministic **`baseline_payer@1.0.0`** without crashing `/v1/payments/score` | **PASS** |
| **External AI Provider Unavailable** | `synthesize_grounded_draft(...)` without `OPENAI_API_KEY` or `langgraph` in `backend/.venv` | Logged `langgraph_investigator_fallback`, produced **`prahari-grounded-fallback-v1`** draft with `1` grounded evidence claim | **PASS** |
