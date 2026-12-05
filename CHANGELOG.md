# Changelog

All notable changes to PRAHARI Layer 1 Backend are documented in this file.

## [0.1.0] - 2026-12-05

### Added
- **B0–B1:** Monorepo scaffold, `uv` + `poethepoet` tasks, 13 Supabase Postgres migrations (`prahari` schema, forced RLS, monthly partitions, append-only triggers, `pg_cron` + `pg_net` schedules), SQLAlchemy Core tables mirror, and 10 ADRs.
- **B2:** Settings (`SecretStr`), injected `Clock` + `Asia/Kolkata` utilities, integer `Paise` arithmetic & largest-remainder allocation, AES-256-GCM keyring, blind index & consortium HMAC hashing, PII-redacted `structlog` JSON logging, RFC 9457 error mapping, Prometheus metrics, and OpenAPI exporter.
- **B3:** Supabase JWT JWKS/HS256 auth + DB `memberships` RBAC (`Permission` matrix), HMAC-SHA256 machine `SignedClient` + timestamp/nonce replay protection, GCRA rate limiter, transactional idempotency keys, and admin client/membership management.
- **B4–B5:** Ingestion APIs (customers, accounts, VPAs, liquidity events, single & 1,000-row batch transactions, risk feeds) and differential-tested online `FeatureStore` implementations (In-Memory, Redis Lua `features_v1.lua`, Postgres) + Welford & FIFO dwell streaming algorithms.
- **B6–B7:** Pre-debit scoring critical path (`Server-Timing`), rule DSL policy evaluator with shadow mode & replay simulation, payment intervention state machine (`DELAY`, `TRUSTED_CONFIRM`, `HOLD_FOR_REVIEW`), transactional outbox relay, `FOR UPDATE SKIP LOCKED` job queue, signed `/internal/jobs/tick`, and SSRF-guarded signed webhooks.
- **B8–B9:** Mule monitoring alerts & SLA cases with optimistic locking, RBI Draft KYC (11 Sep 2026) SOP Debit Hold engine, four-eyes `ACCOUNT` dual approval, Jinja2 `SandboxedEnvironment` localized notices (`en`/`hi`/`bn`), deadline sweepers, and JSON/CSV MIS & breach reports.
- **B10–B12:** Cross-bank golden-hour taint tracer (`HAIRCUT`, `FIFO`, `LIFO`), tenant-scoped recommendations & bounded Cytoscape neighbourhood graph, consortium hub signal sharing (`RELEASED_GENUINE` decay, union-find DSU clustering, `SECURITY DEFINER` lookup `<= 500`), investigator evidence bundles with claim verification (`422 unknown_evidence`), STR maker-checker, synthetic STR/NCRP exports, and hash-chain `verify-audit`.
- **B13:** 3-bank scenarios (`digital_arrest`, `mule_ring`, `kirana_fp_guard`), `POST /v1/dev/scenarios/{name}:run` (`dev`/`demo` only), CLI `scenario`/`replay`/`partitions`, Schemathesis contract smoke tests, Locust + p95 latency benchmark, multi-stage non-root Dockerfile, operational runbooks, and release documentation.
