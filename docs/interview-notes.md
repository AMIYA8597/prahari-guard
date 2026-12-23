# PRAHARI — Interview Notes

> Living notes captured after each phase for engineering and fintech domain defence.

## Phase B0 — Repository bootstrap and engineering tooling
- Hexagonal modular monolith (`domain` / `ports` / `application` / `adapters` / `api`) paired with strict static gates (`ruff`, `mypy --strict`, `bandit`, `pip-audit`, `detect-secrets`).
- Banned-API ruff rules enforce `Clock` injection (`datetime.now()`/`time.time()` forbidden outside `core/clock.py`) so all time-bound RBI SOP transitions remain deterministically testable.
- Ten initial ADRs document key architectural trade-offs (monolith vs microservices, Supabase SQL migrations vs Alembic, SQLAlchemy Core vs ORM, Postgres outbox/queue, free-tier sweepers, integer paise, keyed HMAC vs OPRF).

## Phase B1 — Database schema, roles, RLS and partitions
- Multi-tenant isolation uses defence in depth: application transactions set `app.tenant_id` locally while Postgres `FORCE ROW LEVEL SECURITY` restricts least-privilege roles (`prahari_api`, `prahari_worker`) so any missing `WHERE` clause fails closed with 0 rows or SQLSTATE `42501`.
- Cross-bank consortium data is hidden from tenant-scoped direct `SELECT`s and exposed only through `SECURITY DEFINER` function `prahari.consortium_lookup()` with `SET search_path = ''` and a 500-ID cap.
- Partitioned high-volume tables (`transactions`, `payment_decisions`) use monthly range partitions with no default partition so missing partitions fail loudly; append-only event/audit tables enforce immutability via `REVOKE UPDATE` + `BEFORE UPDATE OR DELETE` triggers.

## Phase B2 — Core platform
- Every financial value uses integer paise (`Paise` `NewType` + `largest_remainder_allocate`), and every timestamp uses UTC with injected `Clock` + `Asia/Kolkata` SOP day-counting (`eod_ist`/`sod_ist`), avoiding float drift and midnight boundary bugs.
- Keyed HMAC blind indexes (`BlindIndexer`) and key-id-prefixed AES-256-GCM encryption (`AesGcmKeyring`) support zero-downtime key rotation while structlog's trailing redaction processor strips Indian mobiles, VPAs, emails, and account digits before JSON output.
- RFC 9457 `application/problem+json` error handlers, streaming `BodyLimitMiddleware`, `RequestIdMiddleware`, `Server-Timing`, and Prometheus `/metrics` establish uniform observability and safe failure contracts across all routes.

## Phase B3 — Authentication, authorisation, rate limiting, idempotency
- Human auth validates Supabase JWTs against cached JWKS keys (`RS256`/`ES256` allowlist, single-flight refresh on unknown `kid`, `exp`/`nbf` evaluated against injected `Clock`) and loads roles strictly from `prahari.memberships` via `SECURITY DEFINER` RPC `memberships_for_user()`, ignoring user-editable `user_metadata`.
- Machine auth (`prk_<live|test>_<prefix>_<secret>`) combines HMAC-peppered key lookup, AES-GCM-encrypted signing secrets, canonical request HMAC-SHA256 signatures, ±300 s clock-skew check, and Redis-backed (Postgres-fallback) nonce replay protection.
- Route-class GCRA rate limiting (`429` + `RateLimit-*` + `Retry-After`) and S9.17 `Idempotency-Key` state (`ACQUIRED`/`REPLAY`/`CONFLICT`/`IN_PROGRESS`) protect mutating endpoints while cross-tenant object references return `404`.

## Phase B4 — Ingestion APIs
- Customers, accounts, VPAs, and transactions normalise identifiers via domain-consistent canonicalization and store only AES-256-GCM ciphertexts (`keyring`) plus keyed HMAC-SHA256 blind indexes (`BlindIndexer`) — plaintext PII never touches Postgres columns or structured logs.
- Liquidity events (`balance_delta`) apply row-level pessimistic locking (`SELECT ... FOR UPDATE`), advance `accounts.balance_paise` strictly via integer paise arithmetic, and emit non-blocking `mule.features.update` outbox jobs.
- Batch transaction ingestion deduplicates idempotently on `txn_ref` through the `transaction_refs` table with `ON CONFLICT DO NOTHING` semantics, enforcing declared limits (`max 1000` per batch) and writing corresponding audit trail rows cleanly inside `tenant_tx`.

## Phase B5 — Online feature store
- `features_v1.lua` evaluates payer 1h/24h zset velocity, 168-hour UTC bucket 7d rollups, Welford log-amount baseline, payee edge whitelist cooling, local mule score, consortium cache, and mobile risk in one Redis round trip (`EVALSHA` with automatic `NOSCRIPT` reload), returning JSON `null` for any missing field in `FeatureSchemaFs1` (`fs-1`).
- Welford running variance only updates on settled (`EXECUTED`) debits — never on scam attempts — so ongoing fraud bursts do not inflate `amount_z` denominators or poison the payer's baseline.
- `InMemoryFeatureStore` and `PostgresFeatureStore` share pure FIFO dwell matching (`update_dwell`, capped at 200 lots / 72h, preserving exact integer paise) and exact UTC hour buckets, while `ResilientFeatureStore` bounds Redis latency via `FEATURE_STORE_TIMEOUT_MS` and degrades cleanly to Postgres or empty-snapshot policy fallback.

## Phase B6 — Real-time scoring, policy engine, payment interventions
- Scoring separates interpretable prior/ML probabilities (`BaselinePayerModel` + `fuse_payee_risk`) from the Policy DSL (`compile_policy` + `evaluate_policy`), evaluating every rule without short-circuiting so all triggered obligations (`DELAY`, `TRUSTED_CONFIRM`, `WARN`) and top reasons are preserved alongside `ACTION_PRECEDENCE`.
- Customer protection controls enforce 24-hour cooling periods on both payee whitelisting and trusted-contact enrollment (`T-PAY-03` falls back to `DELAY` + `WARN` + `TRUSTED_CONTACT_UNAVAILABLE` until active), while all mutating transitions write immutable `payment_events`, transactional `outbox` jobs, and hash-chained `audit_log` entries inside one transaction.
- `SHADOW` policies run side-by-side against live traffic logging `shadow_policy_diff` events without mutating customer responses, and policy activation enforces four-eyes maker-checker separation after offline replay simulation (`:simulate` -> `:approve` -> `:activate`).

## Phase B7 — Job queue, outbox relay, worker, scheduler
- Background side effects (webhooks, notifications, audit fan-outs, mule updates) flow from business transactions through `prahari.outbox`, relayed into deduplicated `jobs` (`dedupe_key = "{event_id}:{handler}"`) via `FOR UPDATE SKIP LOCKED` and claimed under 60-second leases with expired-lease reclamation (`reclaim_expired_leases`).
- Both Supabase `pg_cron`+`pg_net` (`ping_api_tick()`) and the backup GitHub Actions cron (`.github/workflows/ticker.yml`) authenticate to `POST /internal/jobs/tick` using `X-Tick-Timestamp` + `X-Tick-Signature` HMAC-SHA256 within ±300 s, while overdue payment sweeps stamp `effective_at = deadline` (never the sweeper's late clock time) and export `SWEEPER_LAG_SECONDS`.
- Outbound webhook delivery validates every target URL and resolved DNS IP against SSRF blocks (`localhost`, loopback, RFC1918 private ranges, `169.254/16` metadata links, non-HTTPS outside `dev`/`test`) and signs requests with `X-Prahari-Webhook-Signature: t=<unix>,v1=<hex>`.

## Phase B8 — Mule monitoring, alerts, cases
- Mule monitoring evaluates `MuleFeatureVector` through `BaselineMuleModel` on `transaction.ingested` / `mule.features.update` jobs, persisting `mule_features` and `mule_scores` and raising deduplicated daily IST alerts (`<kind>:<account_id>:<YYYY-MM-DD>`) that absorb into open cases or open new prioritized SLA cases (`P1`=2h .. `P4`=72h).
- Case mutations (`:assign`, `:close`) enforce optimistic concurrency (`version` column check returning `409 conflict`) and terminal-state guards (`409 invalid_state_transition`), while recording append-only `case_events` and hash-chained `audit_log` rows atomically inside `tenant_tx`.
- Closing a `MULE_SUSPECT` case as `CLOSED_CONFIRMED` inspects `prahari.str_reports` for a `READY`/`FILED_SIMULATED` draft and automatically enqueues a deduplicated `str.check_due` compliance job if none exists, keeping human compliance gates intact.

## Phase B9 — SOP hold engine
- Implements the RBI Draft KYC Amendment (11 Sep 2026) SOP state machine purely in `domain/holds.py` driven by validated YAML (`backend/config/sop/rbi_draft_2026_09_11.yaml` for I-01..I-10), enforcing ₹1,000 minimum threshold, balance-capped amount holds (`I-08`), excluded-account checks, and four-eyes two-approver controls (`NODAL_OFFICER` + distinct `COMPLIANCE_OFFICER`) for last-resort `ACCOUNT`-level holds (`I-10`).
- Customer notices render through Jinja2 `SandboxedEnvironment` + `StrictUndefined` from 39 multilingual `.IN_APP.j2` templates (`en` `APPROVED`; `hi`/`bn` marked `NEEDS_NATIVE_REVIEW`) with last-4 masked account numbers and synthetic nodal-officer details, stored AES-256-GCM encrypted in `prahari.notices` and delivered asynchronously via `hold.notice_due` outbox jobs.
- Deadlines are stored as `next_deadline_at`/`next_deadline_kind` data so overdue transitions sweep idempotently via `FOR UPDATE SKIP LOCKED` stamping `effective_at = deadline` (auto-release on IST day 31 capped at day 60, missed explanations transitioning at EOD day 20, `DECISION_LATE`/`NOTICE_LATE`/`HOLD_EXCEEDED_MAX`/`STR_MISSING_FOR_CONFIRMED_MULE` logged in `prahari.sop_breaches`, and live JSON/CSV MIS aggregation).

## Phase B10 — Complaints, golden-hour trace, recommendations, graph API
- `domain/trace.py` implements S9.11 event-driven lot-level taint propagation (`HAIRCUT`, `FIFO`, `LIFO`) with exact paise conservation via `largest_remainder_allocate`, explicit handling of exit rails (`ATM_CASH`, `CARD_POS`, `CARD_ECOM`), hop/node/debit bounds (`max_hops=6`, `max_nodes=500`, `max_debits_per_node=200`), and cycle safety across cross-bank graphs.
- Cross-bank money-trail tracing runs inside `network_tx` (`app.scope = 'network'`) over transactions/accounts, whereas `trace_recommendations` remain tenant-isolated: each bank views, accepts (`PROPOSED` SOP hold capped by live balance), or rejects only recommendations targeting its own accounts, and querying another tenant's trace or recommendation returns `404`.
- Bounded graph neighbourhood queries (`GET /v1/graph/accounts/{id}/neighbourhood?hops=2`) expose internal edges and hashed/anonymized external bank nodes (`ext:<bank>:<bidx_prefix>`) with node/edge truncation guards while keeping PII ciphertexts encrypted.

## Phase B11 — Consortium hub
- Banks submit only keyed 64-char hex HMAC-SHA256 `net_id` hashes (`POST /v1/consortium/signals` gated by `consortium:share`; raw PII like mobile numbers/VPAs are rejected at schema validation `422`) computed across normalised Indian identifier equivalents (`+91 98765-43210`, `09876543210`, `919876543210` → same `net_id`, `T-CON-01`).
- `aggregate_identifier_risk` computes deterministic decimal risk scores `[0.0000, 1.0000]` across multi-bank signal history where `RELEASED_GENUINE` strictly reduces score and downgrades risk (`CONFIRMED_MULE` → `SUSPECT` → `CLEARED`, `T-CON-03`) so genuine accounts are never permanently blacklisted.
- `consortium.aggregate` workers execute S9.12 union-find (`DSU` with iterative path compression + union by size, differential-tested against NetworkX `T-CON-02`) inside `consortium_tx` while individual banks query up to 500 hashes strictly through the `SECURITY DEFINER` `prahari.consortium_lookup` function (`T-CON-04`, `T-DB-08`), never reading hub tables directly.

## Phase B12 — Investigator backend, STR/NCRP exports, audit verification
- Case evidence bundles (`GET /v1/investigator/cases/{id}/evidence-bundle`) synthesize canonical `EV:<KIND>:<id>` items (`ALERT`, `DECISION`, `MULEFEAT`, `MULESCORE`, `TXN`, `HOLD`, `HOLDEVT`, `NOTE`, `SOPRULE`) directly from tenant-scoped rows (`T-INV-01`), and `create_draft` validates every claim's citations against that live set, failing unknown or uncited claims with `422 unknown_evidence` (`T-INV-02`).
- Least-privilege separation isolates Layer 2 LLM agents (`investigator:read_evidence`, `investigator:write_draft` only -> `403` on draft review and holds, `T-INV-03`), while STR approval (`POST /v1/reports/str/{id}:approve`) enforces distinct-user maker-checker (`approved_by != created_by`, `T-INV-04`) and structured synthetic FIU-IND/NCRP exports carry explicit non-official disclaimers.
- Hash-chain audit verification (`POST /v1/audit:verify` and CLI `prahari verify-audit`) walks ordered `(seq, prev_hash, sha256(prev_hash + canonical_json(body)))` rows per tenant/platform inside `tenant_tx`/`platform_tx` and pinpoints tampering at exact `seq` (`T-AUD-01`).

## Phase B13 — Demo scenarios, replay CLI, load test, Docker, deploy
- End-to-end scenario runners (`digital_arrest` `T-E2E-01`, `mule_ring` `T-E2E-02`, `kirana_fp_guard` `T-E2E-03`) exercise payer-side scoring, cross-bank taint tracing, RBI SOP hold transitions, DSU consortium clustering, and false-positive protection across purely synthetic `PRBA`/`PRBB`/`PRBC` fixtures via both `POST /v1/dev/scenarios/{name}:run` (`ENV in ('dev','demo')` only; unmounted `404` in `prod`) and `prahari scenario run`.
- Contract fuzzing with Schemathesis (`tests/api/test_schemathesis.py`) verifies OpenAPI conformance with zero unhandled 5xx responses across routes, while `tests/perf/test_scoring_perf.py` (`T-PAY-13`) and `tests/perf/locustfile.py` benchmark server-side scoring p95 below 30 ms using `InMemoryFeatureStore`.
- Production packaging adds a multi-stage non-root `backend/Dockerfile`, CI coverage artifacts + OpenAPI drift guard, `prahari replay`/`partitions ensure`/`archive` operational CLI commands, `CHANGELOG.md`, and runbooks (`docs/runbooks/`).
