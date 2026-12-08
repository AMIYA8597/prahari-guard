# PART 6 — Milestone 2: PostgreSQL Integration Report

- **Date**: 2026-12-06 (IST)
- **Database Engine**: Isolated `PostgreSQL 18.0` on `127.0.0.1:54322` (16 migrations applied)
- **Status**: **PASS (26/26 live PostgreSQL tests executed and passing; 2 Redis tests `BLOCKED`)**

---

## 1. Initial Run vs. Remediated Execution

### 1.1 Initial Unedited Execution (`pytest -m "integration or redis" -v`)
- **Result**: `14 passed, 7 failed, 1 error, 2 skipped` (`24` collected)
- **Findings Exposed by Live PostgreSQL**:
  1. **Production Code Defect #1 (`workers_repo.py`)**: `enqueue_job` and `relay_outbox` used `.on_conflict_do_nothing(index_elements=[tables.jobs.c.dedupe_key])` without matching the partial unique index predicate (`WHERE dedupe_key IS NOT NULL AND status IN ('QUEUED', 'RUNNING')` on `jobs_dedupe_active`), raising `InvalidColumnReferenceError` in live PostgreSQL.
  2. **Production Code Defect #2 (`consortium_repo.py`)**: `recompute_clusters` executed `DELETE FROM prahari.consortium_clusters`, failing with `InsufficientPrivilegeError` under least-privilege roles `prahari_api` / `prahari_worker` (which intentionally lack `DELETE` on `consortium_clusters`). Fixed by marking retired clusters `size = 0` via `UPDATE`, upserting active clusters via `ON CONFLICT (cluster_id) DO UPDATE`, and filtering `size > 0` in `list_clusters` / `get_cluster`.
  3. **Test Parity Defect (`test_schema_and_rls.py`)**: `_SA_TYPE_MAP` checked `isinstance(col_type, Integer)` before `BigInteger` (`BigInteger` subclasses `Integer` in SQLAlchemy), causing `test_t_db_02_schema_parity` to misclassify `bigint` columns as `integer`. Also added `evidence_files` (migration 16) to `TENANT_SCOPED_TABLES`, `ENUM_COLUMN_MAP`, and `db_rows.py`.
  4. **Test Fixture Drift**: `integration_db_url` fixture missing in `tests/integration/conftest.py`; `test_cases_db.py`, `test_consortium_db.py`, `test_investigator_db.py`, `test_payments_db.py`, `test_trace_db.py`, `test_workers_db.py`, and `test_feature_stores_db_redis.py` had stale `tenants`/`accounts`/`transactions` setup SQL (lowercase `code`, non-existent `status` column, duplicate `bank_code`, empty `declared_profile`, non-12-digit `rrn`, or worker role inserting into `tenants`).

### 1.2 Final Verified Live PostgreSQL Execution
- **Command**: `uv run pytest -m "integration or redis" -v` (with `TEST_DATABASE_URL`, `DATABASE_URL` as `prahari_api`, `WORKER_DATABASE_URL` as `prahari_worker`)
- **Result**: **26 passed (PostgreSQL), 2 skipped (Redis — classified `BLOCKED`)**, `0 failed`, `0 errors` in `22.81s`.
- **Static Quality Post-Fix**: `ruff format --check src tests` (`220` files clean), `ruff check src tests` (clean), `mypy --strict src` (`143` files clean).

---

## 2. Verified Database Capabilities

| Area | Verification Test(s) | Classification |
| --- | --- | --- |
| Schema, 16 migrations, 49 tables & enum parity | `test_t_db_01_migrations_applied`, `test_t_db_02_schema_parity`, `test_t_db_03_enum_parity` | **PASS** |
| Partition creation & missing future partition error | `test_t_db_07_partitions_and_missing_partition_failure` | **PASS** |
| Auth `SECURITY DEFINER` RPCs, nonces & idempotency | `test_security_definer_auth_rpcs_and_stores` | **PASS** |
| Ingestion & encrypted account seeding | `test_postgres_ingest_and_risk_feeds` | **PASS** |
| Payment decision immutability trigger | `test_t_pay_10_decision_evidence_immutable_and_rls`, `test_decision_immutability_trigger` | **PASS** |
| Cases, alerts, holds, trace & consortium repos | `test_cases_and_alerts_rls_roundtrip`, `test_postgres_holds_rls_concurrency_and_sweeper`, `test_cross_bank_trace_and_recommendation_rls`, `test_consortium_rls_and_security_definer_lookup_t_db_08` | **PASS** |
| Audit hash-chain, concurrent appends & rollback | `test_investigator_audit_chain_tamper_detection_t_aud_01`, `test_m2_concurrent_audit_chain_rollback_and_pooling` | **PASS** |
| Evidence quarantine DB + SHA-256 lifecycle | `test_m2_evidence_quarantine_postgres_lifecycle` | **PASS** |
| Outbox relay, `SKIP LOCKED`, retry & dead-letter | `test_postgres_skip_locked_concurrent_claim_and_outbox_relay`, `test_m2_outbox_retry_dedupe_and_dead_letter_postgres` | **PASS** |
