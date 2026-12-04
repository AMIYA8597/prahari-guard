# ADR-0008: Postgres RLS as Defence in Depth with Dedicated App Roles

- **Status:** Accepted
- **Date:** 2026-12-04
- **Deciders:** Amiya Chowdhury

## Context

PRAHARI is multi-tenant (multiple participating banks, a consortium hub, and a platform scope) running inside a single Postgres schema (`prahari`). A single missing `WHERE tenant_id = ...` clause in application code would leak sensitive fraud alerts, holds, or encrypted PII across banks.

## Decision

Enforce tenant isolation at **two layers**:

1. Application layer: every tenant-scoped operation enters `tenant_tx(tenant_id)` (or explicit `network_tx` / `consortium_tx` / `platform_tx`), and cross-tenant lookups return `404` rather than `403`.
2. Database layer: the API and worker connect as dedicated least-privilege roles (`prahari_api`, `prahari_worker`) — never `postgres` and never Supabase `service_role`. Every tenant-scoped table has `ENABLE` and `FORCE ROW LEVEL SECURITY`, checking `tenant_id = prahari.current_tenant()`. Schema `prahari` is excluded from PostgREST exposure.

## Alternatives Considered

- **Application-only `WHERE tenant_id = ?` filtering:** Rejected because a single developer mistake silently leaks cross-tenant data.
- **Separate database or schema per bank:** Rejected because cross-bank golden-hour tracing (`network` scope) and free-tier Supabase resource limits make single-schema RLS cleaner and simpler to migrate.

## Consequences

- **Positive:** Even a buggy SQL query fails closed with zero rows (`T-DB-05`) or `42501` (`T-DB-04`).
- **Negative / Trade-offs:** Pre-tenant authentication lookups (`memberships_for_user`, `api_client_by_prefix`) and cross-bank `consortium_lookup` require carefully audited `SECURITY DEFINER` functions with `search_path = ''`.
- **Follow-up / Revisit Trigger:** At scale (S15), high-volume banks may be pinned to dedicated Postgres clusters using the same repository ports.
