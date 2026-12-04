# ADR-0002: Supabase CLI SQL Migrations Over Alembic

- **Status:** Accepted
- **Date:** 2026-12-04
- **Deciders:** Amiya Chowdhury

## Context

PRAHARI uses Supabase Postgres features extensively: Row-Level Security (`ENABLE` / `FORCE ROW LEVEL SECURITY`), custom database roles (`prahari_api`, `prahari_worker`, `prahari_readonly`), declarative monthly range partitioning, `SECURITY DEFINER` lookup functions, `pg_cron` + `pg_net` schedules, Supabase Vault secrets, and append-only triggers.

## Decision

Use **Supabase CLI SQL migrations** (`supabase/migrations/`) as the single source of truth for schema evolution, paired with SQLAlchemy 2.0 Core `Table` definitions in `adapters/db/tables.py` verified by an automated schema-parity integration test (`T-DB-02`) and enum-parity test (`T-DB-03`).

## Alternatives Considered

- **Alembic autogenerate:** Rejected because Alembic does not natively manage RLS policies, role grants, `SECURITY DEFINER` functions, partition helpers, `pg_cron` jobs, or Vault integration without extensive custom DDL strings anyway, and autogenerate drifts easily on Postgres-specific constructs.
- **Hand-managed SQL scripts without a migration runner:** Rejected because migration ordering, checksum tracking, and local/remote parity (`supabase db reset` / `supabase db push`) are error-prone without a tool.

## Consequences

- **Positive:** Full control over Postgres DDL, identical workflow for local Docker Supabase and hosted Supabase, and clean separation from application ORM/Core models.
- **Negative / Trade-offs:** Developers must keep `adapters/db/tables.py` and `domain/enums.py` in sync with SQL migrations; caught automatically in CI via `T-DB-02` and `T-DB-03`.
- **Follow-up / Revisit Trigger:** None expected for Layer 1; Layer 2 (`pgvector`) will add new SQL migrations through the same mechanism.
