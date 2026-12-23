# PRAHARI — Database Security Architecture

> **Source of Truth:** `supabase/migrations/*.sql` synced with `backend/src/prahari/adapters/db/tables.py` (verified offline by `tests/unit/test_db_metadata.py`).

## 1. Roles & Least-Privilege Separation

1. `prahari_api`: FastAPI API role (`SELECT, INSERT, UPDATE` only on schema tables; NO `DROP`, NO `TRUNCATE`, NO `UPDATE/DELETE` on append-only tables). Never connects as `postgres` or uses Supabase `service_role`.
2. `prahari_worker`: Background queue/trace/maintenance worker (`SELECT, INSERT, UPDATE` plus scoped `DELETE` only on `jobs`, `idempotency_keys`, `request_nonces`, published `outbox` rows and expired revocation rows for retention purges).
3. `prahari_readonly`: Read-only inspection role (`SELECT` only).

## 2. Transaction-Local Tenant Isolation (`tenant_tx`)

Every tenant-scoped query runs inside `tenant_tx(engine, tenant_id)` (`backend/src/prahari/adapters/db/uow.py`), executing:
- `SET LOCAL app.tenant_id = '<tenant_uuid>'`
- `SET LOCAL app.scope = 'tenant'`

Postgres Row-Level Security (`FORCE ROW LEVEL SECURITY`) enforces `tenant_id = prahari.current_tenant()` so even pooled connections or bugs in SQLAlchemy queries cannot read or mutate another tenant's rows.

## 3. Row-Level Security Coverage

- **Tenant-isolated tables (`tenant_isolation` policy):** `memberships`, `api_clients`, `tenant_counters`, `customers`, `trusted_contacts`, `accounts`, `account_vpas`, `liquidity_events`, `payee_edges`, `transactions`, `transaction_refs`, `payment_decisions`, `payment_decision_refs`, `payment_events`, `policies`, `shadow_scores`, `mule_features`, `mule_scores`, `alerts`, `cases`, `case_notes`, `case_events`, `holds`, `hold_events`, `hold_explanations`, `lea_instructions`, `notices`, `sop_breaches`, `complaints`, `trace_recommendations`, `ai_drafts`, `str_reports`, `ncrp_reports`, `idempotency_keys`, and **`evidence_files`** (`supabase/migrations/20261205130000_evidence_files.sql`).
- **System / Global / Hub tables hardened in `20261205120000_security_rls_hardening.sql`:**
  - `prahari.models`: `FORCE ROW LEVEL SECURITY`; authenticated read allowed, writes restricted strictly to `prahari.current_scope() = 'platform'`.
  - `prahari.app_config`: `FORCE ROW LEVEL SECURITY`; writes restricted strictly to `platform` scope.
  - `prahari.request_nonces`: `FORCE ROW LEVEL SECURITY`; restricted to `prahari_api, prahari_worker` (zero anonymous/readonly access).
  - `prahari.consortium_signals`: Insert policy enforces `prahari.current_scope() in ('consortium', 'platform')` AND `(prahari.current_tenant() is null or reporting_tenant_id = prahari.current_tenant())`.

## 4. Immutability & Tamper-Evident Audit Chain

- Append-only triggers (`before update or delete ... execute function prahari.forbid_mutation()`) protect `audit_log`, `payment_events`, `hold_events`, and `case_events`.
- `audit_log` rows are serialized per tenant via `pg_advisory_xact_lock(hashtext('audit:' || tenant_id))` and hash-chained via `SHA-256(prev_hash || canonical_json(body))`.

## 5. Verification Boundary Note

- **Verified offline:** SQL migration & SQLAlchemy Core schema parity (`test_db_metadata.py`), static SQL/RLS tests (`tests/security/test_db_security.py`), AAD binding unit/repository tests.
- **Live DB execution (2026-12-13):** `poe test-int` ran against a freshly migrated disposable PostgreSQL 18 (all 20 migrations): 81 passed, 2 skipped (live Redis not running). Repository tests run as `prahari_api`/`prahari_worker`, and CI sets `PRAHARI_REQUIRE_LIVE_DB=1` so a DB-gated skip fails.
