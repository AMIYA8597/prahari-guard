# PRAHARI — Data Retention & Erasure Policy

> **Implementation:** `backend/src/prahari/application/retention.py` (`DEFAULT_RETENTION_POLICIES`) + worker cleanup handlers (`jobs`, `idempotency_keys`, `request_nonces`).
> **Regulatory Distinction:** PRAHARI distinguishes draft operational timelines (e.g., RBI Draft SOP 2026-09-11 in `docs/sop-interpretation.md`) from statutory mandates under PMLA/RBI KYC Master Directions and DPDP Act, 2023. All production deployments require formal legal sign-off on final retention schedules.

## 1. Configured Retention Table (`DEFAULT_RETENTION_POLICIES`)

| Category | Table / Store | Retention Rule | Deletion / Archival Mechanism |
| --- | --- | --- | --- |
| `audit_events` | `prahari.audit_log` | **Retain indefinitely (`retain_forever=True`)** | Append-only DB trigger (`forbid_mutation()`); never deleted or updated. |
| `evidence_records` | `prahari.hold_events`, `case_events`, `payment_events`, `evidence_files` | **Retain indefinitely (`retain_forever=True`)** | Immutable event logs; RBI/AML recordkeeping floor modeled as >= 5 years post-closure before cold archival. |
| `idempotency_keys` | `prahari.idempotency_keys` | **7 days** | Pruned beyond 7 days via `prahari_worker` (`DELETE` grant scoped to cleanup). |
| `request_nonces` | `prahari.request_nonces` | **1 day** | Pruned past HMAC replay window (`prahari_worker`). |
| `published_outbox` | `prahari.outbox` (`published_at IS NOT NULL`) | **30 days** | Archivable/prunable after confirmed delivery. |
| `completed_jobs` | `prahari.jobs` (`status='DONE'`) | **30 days** (`DEAD` retained for forensics) | Scoped cleanup via `prahari_worker`. |

## 2. PII Minimization & Crypto-Shredding Support

- **PII Erasure Compatibility (DPDP Act, 2023):** Because `audit_log` is append-only (`R11`), `audit_log` records contain opaque `UUID`s and sanitized event codes — **not** raw customer PII (`mobile`, `email`, `name`, `account_number`). Erasure or key-destruction of tenant PII rows in `customers` / `accounts` leaves the audit hash chain valid while making historical encrypted PII unreadable.
- **Evidence Quarantine Pruning:** `REJECTED` evidence payloads have their quarantined blobs unlinked (`delete_quarantined`) immediately upon rejection while retaining metadata (`sha256_hex`, verdict, rejection reason) in `evidence_files` and `audit_log`.
