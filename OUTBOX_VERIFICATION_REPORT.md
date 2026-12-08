# PART 6 — Milestone 2: Outbox & Audit Integrity Verification Report

- **Date**: 2026-12-06 (IST)
- **Database Engine**: Live `PostgreSQL 18.0` (`127.0.0.1:54322`)
- **Status**: **PASS**

---

## 1. Transactional Outbox Verification

| Requirement | Test | Verified Behavior | Classification |
| --- | --- | --- | --- |
| Event creation in same transaction as business operation | `test_t_pay_10_decision_evidence_immutable_and_rls`, `test_postgres_holds_rls_concurrency_and_sweeper` | Payment/hold persistence writes decision/hold row + event row + `audit_log` atomically inside `tenant_tx()` | **PASS** |
| Worker pickup (`FOR UPDATE SKIP LOCKED`) | `test_postgres_skip_locked_concurrent_claim_and_outbox_relay` (`prahari_worker`) | Two concurrent workers (`w1`, `w2`) claim disjoint job IDs (`ids1.isdisjoint(ids2)`) | **PASS** |
| Relay & duplicate delivery prevention | `test_m2_outbox_retry_dedupe_and_dead_letter_postgres` | `relay_outbox` publishes unpublished rows once (`published_at` set, 2nd call relays `0`); `enqueue_job` with duplicate `dedupe_key` returns `False` via fixed `jobs_dedupe_active` partial unique index | **PASS** |
| Retry backoff & failure tracking (`DEAD`) | `test_m2_outbox_retry_dedupe_and_dead_letter_postgres` | Attempt 1 failure sets `status='QUEUED'` with future `run_at` (`jobs_retried >= 1`); attempt 2 past `max_attempts` sets `status='DEAD'` (`jobs_dead >= 1`) and records `ValueError: simulated downstream sink failure` in `last_error` | **PASS** |

---

## 2. Audit Integrity & Limitations

| Requirement | Test | Verified Behavior | Classification |
| --- | --- | --- | --- |
| Append-only enforcement | `test_t_db_06_append_only_tables_immutable`, `test_m2_roles_and_anon_authenticated_boundaries` | `prahari_api` and `prahari_worker` blocked from `UPDATE`/`DELETE` and cannot `DISABLE TRIGGER audit_log_append_only` | **PASS** |
| Concurrent hash-chain creation | `test_m2_concurrent_audit_chain_rollback_and_pooling` | 10 parallel `tenant_tx()` tasks serialize per-tenant via `pg_advisory_xact_lock(hashtext('audit:' \|\| tenant_id))`, yielding unbroken `seq` `1..10` | **PASS** |
| Failed insertion & transaction rollback | `test_m2_concurrent_audit_chain_rollback_and_pooling` | Raising `RuntimeError` inside `tenant_tx()` after `append_audit_entry()` rolls back cleanly; next append takes `seq=11` and `verify_audit()` confirms `ok=True, checked_count=11` | **PASS** |
| Tamper detection | `test_investigator_audit_chain_tamper_detection_t_aud_01` | Simulated admin mutation on `seq=2` detected at exact `broken_at_seq=2` | **PASS** |

### Documented Limitation of Database-Resident Hash Chains
- Because the SHA-256 hash chain resides inside PostgreSQL `prahari.audit_log`, a host/DBA possessing `postgres` superuser credentials can disable `audit_log_append_only`, rewrite `seq` 1..N hashes consistently, and re-enable the trigger without breaking internal chain consistency. External tamper-evidence requires periodic off-box anchoring (e.g., WORM object storage / immutable external log sink of periodic chain tips), which is outside Layer 1 scope.
