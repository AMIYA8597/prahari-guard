# PRAHARI — Architectural Decisions Log

All foundational architectural choices are documented as formal Architecture Decision Records under [`docs/adr/`](docs/adr/):

| ADR | Title | Summary |
| --- | --- | --- |
| [ADR-0001](docs/adr/0001-modular-monolith-hexagonal.md) | Modular Monolith & Hexagonal Boundaries | Pure `domain/` -> `ports/` -> `application/` -> `adapters/` -> `api/`, avoiding premature microservice overhead on free-tier constraints. |
| [ADR-0002](docs/adr/0002-supabase-sql-migrations.md) | Supabase CLI SQL Migrations as Single Authority | Canonical migrations live solely in `supabase/migrations/`, verified against `adapters/db/tables.py` via schema-parity tests (`T-DB-02`). |
| [ADR-0003](docs/adr/0003-sqlalchemy-core-over-orm.md) | SQLAlchemy 2.0 Core (Async) over ORM | Explicit SQL Core expressions eliminate accidental N+1 lazy loading and give direct control over `RETURNING`, upserts, and locking. |
| [ADR-0004](docs/adr/0004-postgres-queue-and-outbox.md) | Postgres Transactional Outbox & Queue | Guarantees atomic business write + event publication using `FOR UPDATE SKIP LOCKED` without operating a separate broker in Layer 1. |
| [ADR-0005](docs/adr/0005-deadlines-as-data-and-sweepers.md) | Deadlines as Persisted Data & Idempotent Sweepers | Stores concrete IST timestamps (`next_deadline_at`) so late sweeps apply transitions with `effective_at = deadline` cleanly. |
| [ADR-0006](docs/adr/0006-integer-paise-for-money.md) | Integer Paise (`int`/`bigint`) for All Monetary Amounts | Eliminates binary floating-point rounding drift across splits, hold caps, and largest-remainder taint conservation. |
| [ADR-0007](docs/adr/0007-keyed-hmac-identities.md) | Keyed HMAC-SHA256 & AES-256-GCM Envelope Encryption | Protects predictable 10-digit Indian phone numbers and VPAs against brute-force reversal in blind indexes and consortium matching. |
| [ADR-0008](docs/adr/0008-rls-defence-in-depth.md) | PostgreSQL Row-Level Security Defence in Depth | Every tenant query runs inside `tenant_tx` setting transaction-local `app.tenant_id`; consortium tables are accessible only via `SECURITY DEFINER` `consortium_lookup()`. |
| [ADR-0009](docs/adr/0009-rule-dsl-without-eval.md) | Typed Declarative YAML Policy DSL | Compiles versioned YAML rule trees without `eval()` and enforces simulation + maker-checker activation. |
| [ADR-0010](docs/adr/0010-baseline-heuristic-models.md) | Calibrated Baseline YAML Models Ahead of Layer 2 ML | Provides deterministic, auditable logistic-linear scorers and reason codes while keeping ports open for ONNX models. |
