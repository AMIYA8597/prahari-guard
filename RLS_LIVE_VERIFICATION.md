# PART 6 — Milestone 2: RLS Live Verification Report

- **Date**: 2026-12-06 (IST)
- **Database Engine**: Live `PostgreSQL 18.0` (`127.0.0.1:54322`)
- **Status**: **PASS**

---

## 1. Tenant Isolation & Least-Privilege Boundaries Verified

| Boundary Checked | Test / Evidence | Observed Outcome | Classification |
| --- | --- | --- | --- |
| Tenant B cannot read Tenant A records across all 35 tenant-scoped tables (including `evidence_files`) | `test_t_db_04_rls_tenant_isolation_all_tables` (`prahari_api`) | `SELECT` returned `[]` across all 35 tables | **PASS** |
| Tenant B cannot insert rows with Tenant A `tenant_id` | `test_t_db_04_rls_tenant_isolation_all_tables` (`prahari_api`) | Raised `DBAPIError` (`SQLSTATE 42501`) on all 35 tables | **PASS** |
| Tenant B cannot update / steal Tenant A ownership | `test_t_db_04_rls_tenant_isolation_all_tables` (`prahari_api`) | `UPDATE` matched `0` rows (`rowcount == 0`) | **PASS** |
| Tenant B cannot delete protected / append-only records | `test_t_db_06_append_only_tables_immutable[prahari_api/prahari_worker]` | `UPDATE` and `DELETE` rejected on `audit_log`, `payment_events`, `hold_events`, `case_events` | **PASS** |
| Empty/missing `app.tenant_id` fails closed | `test_t_db_05_rls_fails_closed_without_tenant` | `prahari_api` saw `[]` across all 35 tenant tables + `audit_log` | **PASS** |
| `evidence_files` cross-tenant denial | `test_m2_evidence_quarantine_postgres_lifecycle` (`PostgresEvidenceRepository` as `prahari_api`) | Tenant B `get_record`, `list_for_case`, `record_scan_verdict` denied (`NotFoundError` / `[]`) | **PASS** |
| Consortium & model/config RLS boundaries | `test_t_db_08_consortium_isolation_and_lookup`, `test_models_app_config_and_consortium_signal_rls`, `test_consortium_rls_and_security_definer_lookup_t_db_08` | Tenant scope saw `[]` on consortium tables; `consortium_lookup()` returned only requested `net_id`s (cap 500); tenant scope blocked from mutating `models`/`app_config` or forging another bank's `consortium_signals` | **PASS** |
| Views access boundaries | `SELECT ... FROM information_schema.views WHERE table_schema = 'prahari'` | `0` views exist in `prahari` schema | **NOT APPLICABLE** |
| `SECURITY DEFINER` functions | `pg_proc` inspection + `test_security_definer_auth_rpcs_and_stores` + `test_t_db_08` | All 4 `SECURITY DEFINER` functions (`api_client_by_prefix`, `consortium_lookup`, `memberships_for_user`, `ping_api_tick`) pin `search_path = ""` and return least-privilege fields | **PASS** |
| `anon`, `authenticated`, `prahari_readonly`, `prahari_api` restrictions | `test_m2_roles_and_anon_authenticated_boundaries` | `anon`/`authenticated` denied `prahari` schema; `prahari_readonly` denied `INSERT`; `prahari_api` denied `ALTER TABLE ... DISABLE TRIGGER` | **PASS** |

---

## 2. Service-Role / Superuser Review

- Application runtime (`create_db_engine`) connects strictly as `prahari_api` (`DATABASE_URL`) and `prahari_worker` (`WORKER_DATABASE_URL`), neither of which is superuser or has `BYPASSRLS`.
- `postgres` / `service_role` superusers bypass RLS in PostgreSQL even with `FORCE ROW LEVEL SECURITY`. Therefore, runtime connections must never use `postgres` or Supabase `service_role` credentials (enforced in `DEPLOYMENT_GUIDE.md` and `backend/.env.example`), and integration tests were updated during Milestone 2 to instantiate repositories with `prahari_api` rather than `TEST_DATABASE_URL` (`postgres`).
