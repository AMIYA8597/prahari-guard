# PART 6 — Milestone 2: Database Concurrency & Pooling Report

- **Date**: 2026-12-06 (IST)
- **Database Engine**: Live `PostgreSQL 18.0` (`127.0.0.1:54322`, `asyncpg`)
- **Status**: **PASS**

---

## 1. Concurrency, Pooling & Transaction Boundary Results

| Mechanism Tested | Test | Configuration & Observed Behavior | Classification |
| --- | --- | --- | --- |
| Connection pool saturation & reuse | `test_m2_concurrent_audit_chain_rollback_and_pooling` | `DB_POOL_SIZE=3`, `DB_MAX_OVERFLOW=2` (max 5 pooled connections) serving 10 concurrent `asyncio.gather` `tenant_tx()` transactions cleanly with zero pool timeouts or leaks | **PASS** |
| Per-tenant audit advisory locking | `test_m2_concurrent_audit_chain_rollback_and_pooling` | `pg_advisory_xact_lock(hashtext(...))` serialized 10 concurrent writers to `audit_log` with zero `UniqueViolation` on `(tenant_id, seq)` | **PASS** |
| Worker `FOR UPDATE SKIP LOCKED` | `test_postgres_skip_locked_concurrent_claim_and_outbox_relay` | Concurrent `claim_jobs` workers (`w1`, `w2`) received strictly disjoint job sets | **PASS** |
| Optimistic locking on holds | `test_postgres_holds_rls_concurrency_and_sweeper` | `decide_hold` with stale `expected_version=1` raised `ConflictError` cleanly against live PostgreSQL | **PASS** |
| Transaction boundary & rollback | `test_m2_concurrent_audit_chain_rollback_and_pooling`, `test_t_db_04` | Exception inside `tenant_tx()` rolled back both business and audit inserts atomically; nested savepoints in `test_t_db_04` rolled back cleanly without poisoning outer transaction | **PASS** |
| Pool disposal on shutdown | Milestone 1 `verify_m1_runtime.py` + Milestone 2 tests | `engine.dispose()` closed asyncpg pools cleanly at end of lifespan/tests | **PASS** |
