# Prahari Backend — Testing Strategy (v1.0)

> Source: PRAHARI Layer 1 Backend Master Prompt Pack — Block S, Section S13.

## S13. Testing strategy

### S13.1 Layers and tools

| Layer | Scope | Tools | Location |
| --- | --- | --- | --- |
| Unit | Pure domain and core | pytest | `tests/unit` |
| Property | Invariants (SOP, trace, allocation, policy, money) | Hypothesis (incl. `RuleBasedStateMachine`) | `tests/property` |
| Integration | Repositories, migrations, RLS, queue, Redis | pytest + local Supabase DB + local Redis | `tests/integration` |
| API | Routers, auth, errors, idempotency | httpx `AsyncClient` against `create_app()` | `tests/api` |
| Contract/fuzz | OpenAPI conformance, no 5xx | Schemathesis | `tests/api/test_schemathesis.py` |
| End-to-end | Golden scenarios across banks | pytest + CLI scenario runner | `tests/e2e` |
| Performance | Scoring latency/throughput | Locust (headless) | `tests/perf` |

### S13.2 Database test isolation

- `supabase db reset` applies migrations and `seed.sql` before an integration run (`uv run poe db-reset`).
- Each test runs inside a transaction opened as `postgres`, then `SET LOCAL ROLE prahari_api` (or `prahari_worker`) so RLS applies; the test rolls back at the end. Tests that need commits (queue concurrency) use a dedicated tenant and clean up by tenant id.
- `FrozenClock` / `MutableClock` drive all time-dependent tests; no sleeping.

### S13.3 Mandatory test catalogue (IDs referenced by phases)

**Platform:** T-CORE-01 money formatting & arithmetic never uses float · T-CORE-02 UUIDv7 monotonic within a ms · T-CORE-03 AES-GCM round-trip, tamper detection, key-id rotation · T-CORE-04 blind index stable across normalisation variants · T-CORE-05 problem+json shape for every error class · T-CORE-06 PII redaction of mobile/VPA/account/email in logs.

**Database:** T-DB-01 migrations apply cleanly from zero · T-DB-02 schema parity (tables.py vs DB) · T-DB-03 enum parity (StrEnum vs CHECK) · T-DB-04 RLS: tenant A cannot select/insert/update tenant B rows (every tenant table) · T-DB-05 RLS fails closed with no tenant set (every tenant-scoped table, plus `audit_log`) · T-DB-06 API role cannot update/delete audit or event tables · T-DB-07 partition function creates future months; insert into a missing partition fails · T-DB-08 consortium tables unreadable in tenant scope; `consortium_lookup` returns only requested ids.

**Auth:** T-AUTH-01 valid JWT via JWKS · T-AUTH-02 expired/wrong-aud/wrong-iss/none-alg rejected · T-AUTH-03 role from memberships not metadata · T-AUTH-04 API key + signature happy path · T-AUTH-05 bad signature, skewed timestamp, replayed nonce, revoked key → 401 · T-AUTH-06 missing scope → 403 · T-AUTH-07 cross-tenant object → 404 · T-AUTH-08 rate limit → 429 with Retry-After · T-AUTH-09 idempotency replay/conflict/in-progress.

**Features:** T-FEAT-01 window maths at boundaries · T-FEAT-02 Welford equals two-pass variance (property) · T-FEAT-03 memory vs Postgres vs Redis feature equality on random streams (differential) · T-FEAT-04 FIFO dwell matching conserves paise (property) · T-FEAT-05 Lua script returns full schema with nulls for missing.

**Decisioning:** T-PAY-01 kill switch → DECLINE · T-PAY-02 senior, > ₹50,000, effective trusted contact → TRUSTED_CONFIRM (+ DELAY when ≥ ₹10,000) · T-PAY-03 trusted contact set < 24 h ago → DELAY + WARN + `TRUSTED_CONTACT_UNAVAILABLE` · T-PAY-04 ₹15,000 to new individual payee → DELAY 3,600 s; cancel within lag → CANCELLED; sweeper after lag → APPROVED · T-PAY-05 whitelisted payee past cooling bypasses lag · T-PAY-06 consortium CONFIRMED payee → HOLD_FOR_REVIEW · T-PAY-07 Redis down → degraded path within budget, correct action by amount · T-PAY-08 idempotent replay and conflict · T-PAY-09 every invalid transition → 409 · T-PAY-10 decision evidence immutable (DB trigger) · T-PAY-11 policy: unknown fact rejected; `$threshold` unresolved rejected; precedence; obligations union · T-PAY-12 shadow policy logs differences without changing the response · T-PAY-13 p95 server latency < 30 ms with in-memory store (perf, local).

**SOP:** T-SOP-01 digital contact → notice due placed_at + 5 min · T-SOP-02 no digital contact → due 23:59:59.999 IST next day (test across IST midnight) · T-SOP-03 explanation day 5 → decision due end of day 15 IST · T-SOP-04 late explanation accepted as information, deadline unchanged · T-SOP-05 no explanation → UNDER_REVIEW at end of day 20, decision due end of day 30 · T-SOP-06 missed decision → breach, stays under review · T-SOP-07 CONTINUE_AND_REPORT on day 12 → auto-release at start of day 43 IST (12 + 31) · T-SOP-08 continuation late in window capped at day 60 · T-SOP-09 LEA instruction suspends timers; RELEASE instruction releases · T-SOP-10 account-level needs two distinct approvers, second compliance · T-SOP-11 amount < ₹1,000 or excluded account type rejected; amount capped at balance · T-SOP-12 concurrent decisions: one 200, one 409 · T-SOP-13 Hypothesis state machine: invariants 1–6 of S8.2 hold for random event sequences and clock jumps · T-SOP-14 late sweeper applies transition with effective_at = deadline and records lag · T-SOP-15 confirmed mule without STR → breach after configured days · T-SOP-16 notices contain the SOP-mandated fields and masked account numbers.

**Trace:** T-TRC-01 conservation for all strategies (property) · T-TRC-02 temporal ordering (property) · T-TRC-03 cycles terminate · T-TRC-04 hand-computed 3-hop example per strategy matches expected paise · T-TRC-05 exits counted unrecoverable · T-TRC-06 caps set `truncated` · T-TRC-07 recommendations below ₹1,000 omitted · T-TRC-08 recommendations visible only to the holding bank's tenant.

**Consortium:** T-CON-01 normalisation equivalences (e.g. `+91 98765-43210`, `09876543210`, `919876543210` → same net_id) · T-CON-02 union-find components equal NetworkX connected components on random graphs (NetworkX only in dev dependencies) · T-CON-03 `RELEASED_GENUINE` lowers identifier risk · T-CON-04 lookup batch limit.

**Investigator & reporting:** T-INV-01 bundle evidence IDs resolve to rows · T-INV-02 draft citing unknown evidence → 422 · T-INV-03 agent client cannot approve drafts or touch holds · T-INV-04 STR maker-checker · T-AUD-01 audit chain verifies; tampering a row (as postgres in test) is detected at the right seq.

**E2E:** T-E2E-01 digital-arrest scenario across three banks: victim warnings and delay → second-bank transfer → complaint → trace → accepted recommendations → amount-level holds → explanation absent → CONTINUE_AND_REPORT → auto-release timing, with MIS totals checked · T-E2E-02 mule-ring scenario: consortium sharing flags a ring before the next victim payment · T-E2E-03 genuine kirana merchant with heavy fan-in is not held (false-positive guard).

### S13.4 Gates

`ruff check`, `ruff format --check`, `mypy --strict src`, `bandit -r src -q`, `pip-audit`, unit + property, integration, API, Schemathesis (no 5xx; schema conformance), coverage `domain/` ≥ 90% and total ≥ 85%. Hypothesis profile `ci` uses more examples than `dev`.
