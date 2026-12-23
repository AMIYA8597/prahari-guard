# PRAHARI — Data Retention & Erasure Policy

> **Implementation:** the worker purge `backend/src/prahari/adapters/db/repositories/retention_repo.py` (`PostgresRetentionPurger`, run by the worker every `RETENTION_PURGE_INTERVAL_SECONDS`, at most `RETENTION_PURGE_BATCH` rows per table per run). Windows come from settings through `retention_policy_from_settings()`; `prahari archive` (`adapters/db/retention.py`) is a dry run that counts exactly what the purge would delete, using the same windows and predicates.
> **Regulatory Distinction:** PRAHARI distinguishes draft operational timelines (e.g., RBI Draft SOP 2026-09-11 in `docs/sop-interpretation.md`) from statutory mandates under PMLA/RBI KYC Master Directions and DPDP Act, 2023. All production deployments require formal legal sign-off on final retention schedules.

## 1. Enforced Retention Table

| Category | Table / Store | Retention Rule (default) | Deletion Mechanism |
| --- | --- | --- | --- |
| `audit_events` | `prahari.audit_log` | **Retain indefinitely** | Append-only DB trigger (`forbid_mutation()`); never deleted or updated. |
| `evidence_records` | `prahari.hold_events`, `case_events`, `payment_events`, `evidence_files` | **Retain indefinitely** | Immutable event logs; RBI/AML recordkeeping floor modeled as >= 5 years post-closure before cold archival. |
| `idempotency_keys` | `prahari.idempotency_keys` | Until `expires_at` (keys are written with a **24 h** TTL) | Worker purge, tenant by tenant (table is RLS-scoped). |
| `request_nonces` | `prahari.request_nonces` | **24 h** (`RETENTION_NONCE_HOURS`) by `seen_at` | Worker purge. |
| `published_outbox` | `prahari.outbox` (`published_at IS NOT NULL`) | **7 days** (`RETENTION_OUTBOX_DAYS`) after publication | Worker purge (`prahari_worker` `DELETE` grant, migration `20261212120000`). Unpublished rows are never purged. |
| `finished_jobs` | `prahari.jobs` (`status IN ('SUCCEEDED','DEAD')`) | **14 days** (`RETENTION_JOBS_DAYS`) after `finished_at` | Worker purge. `DEAD` jobs are kept for the same 14-day forensic window, then removed. |
| `revoked_tokens` | `prahari.revoked_tokens` | Until the revoked token's own `expires_at` | Worker purge (an expired token can no longer be replayed). |

## 2. PII Minimization & Crypto-Shredding Support

- **PII Erasure Compatibility (DPDP Act, 2023):** Because `audit_log` is append-only (`R11`), `audit_log` records contain opaque `UUID`s and sanitized event codes — **not** raw customer PII (`mobile`, `email`, `name`, `account_number`). Erasure or key-destruction of tenant PII rows in `customers` / `accounts` leaves the audit hash chain valid while making historical encrypted PII unreadable.
- **Evidence Quarantine Pruning:** `REJECTED` evidence payloads have their quarantined blobs unlinked (`delete_quarantined`) immediately upon rejection while retaining metadata (`sha256_hex`, verdict, rejection reason) in `evidence_files` and `audit_log`.
