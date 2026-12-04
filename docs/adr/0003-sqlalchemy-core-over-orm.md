# ADR-0003: SQLAlchemy 2.0 Core Over ORM

- **Status:** Accepted
- **Date:** 2026-12-04
- **Deciders:** Amiya Chowdhury

## Context

In an async FastAPI backend for regulated payments, implicit database I/O (such as ORM lazy loading), hidden identity-map state, and unpredictable query generation can cause `MissingGreenlet` runtime errors, latency spikes on the < 100 ms scoring path, and accidental cross-tenant state leakage.

## Decision

Use **SQLAlchemy 2.0 Core** (`Table`, `select`, `insert`, `update`, `text()` with bound parameters) over `asyncpg` in `adapters/db/`. Domain entities are plain immutable dataclasses or Pydantic models mapped explicitly in repositories. ORM sessions, relationship lazy loading, and `SELECT *` are prohibited.

## Alternatives Considered

- **SQLAlchemy ORM (`AsyncSession` with mapped classes):** Rejected because even with `expire_on_commit=False`, relationship traversal and unit-of-work dirty tracking add overhead and obscure exact SQL execution on partitioned tables and `FOR UPDATE SKIP LOCKED` queries.
- **Raw `asyncpg` SQL strings everywhere:** Rejected because losing typed column references (`tables.py`) increases typo risk during refactoring and makes dynamic filtering/upserts verbose.

## Consequences

- **Positive:** Every query is explicit, predictable, and inspectable; zero risk of accidental N+1 lazy loads; trivial mapping onto partitioned tables and Postgres-specific `ON CONFLICT` / `RETURNING` clauses.
- **Negative / Trade-offs:** Slightly more boilerplate in repository mappers between `RowMapping` and domain objects.
- **Follow-up / Revisit Trigger:** Revisit only if complex multi-entity object graphs emerge that cannot be cleanly assembled in explicit repository queries.
