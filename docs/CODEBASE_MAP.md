# PRAHARI Codebase Map

Built by reading the code in dependency order (2026-12-08):
- Read in full: migrations, CI and infra, and all of `backend/src` and `backend/config`.
- Read selectively (targeted reads plus greps for each finding), as described in §9.2, §10 and §11:
  - `backend/tests`
  - `ai/`: inference, fusion, investigator and the payer builder in full; the rest scanned.
  - `web/`: the BFF, auth, client and config in full; pages scanned.

Jump to **§12** for the prioritised findings.

> **Status 2026-12-13:** this is the 2026-12-08 snapshot. Items marked *Resolved* below were fixed afterwards; see `docs/progress.md` for each fix and its tests.
Purpose: a durable, reviewable understanding of how the system fits together, plus
anything suspicious noticed along the way. "Observations" are things to verify, not
confirmed bugs, unless marked **BUG**.

---

## 1. Database (`supabase/`)

20 SQL migrations in `supabase/migrations/` are the single source of truth (R10). 17 existed at the snapshot; `20261212120000_worker_retention_purge`, `20261212130000_case_notes_encrypted_body` and `20261213090000_partition_rls_decision_immutability` were added later.
Everything lives in schema `prahari`.

### Roles and session context
- Roles: `prahari_api` (API process), `prahari_worker` (jobs), `prahari_readonly`. All `nologin`
  in the migration; passwords/login are set outside migrations (CI sets them).
- `prahari.current_tenant()` reads `app.tenant_id`; `prahari.current_scope()` reads `app.scope`
  (default `'tenant'`; other values: `platform`, `network`, `consortium`). Both are set
  transaction-locally by the app (`set_config(..., true)`).
- Helpers: `touch_updated_at()` trigger, `forbid_mutation()` trigger (append-only enforcement,
  SQLSTATE 42501).

### Tables by domain (migration order)
| Migration | Tables | Notes |
|---|---|---|
| 01 init | — | schema, `pgcrypto`, `pg_cron`, `pg_net`, roles, helper functions |
| 02 identity | `tenants`, `memberships`, `api_clients`, `request_nonces`, `tenant_counters`, `app_config` | tenant kinds BANK / CONSORTIUM_HUB / PLATFORM; 7 roles; API key prefix `prk_(live|test)_xxxxxxxx`, `key_hash` + encrypted signing secret; `demo_mode` + `clock_offset_seconds` per tenant |
| 03 customers | `customers`, `trusted_contacts`, `accounts`, `account_vpas`, `liquidity_events`, `payee_edges` | PII columns are `*_enc` (AES-GCM) + `*_bidx` (HMAC blind index); one active trusted contact per customer; IFSC regex; `declared_profile` must have `expected_monthly_credit_paise` + `occupation` |
| 04 transactions | `transactions` (range-partitioned monthly on `occurred_at`), `transaction_refs` | rails UPI/IMPS/NEFT/RTGS/INTRA/ATM/CARD; `ensure_monthly_partitions(parent, ahead)` creates prev month … +2 months |
| 05 decisions | `payment_decisions` (partitioned on `created_at`), `payment_decision_refs`, `payment_events`, `policies`, `models`, `shadow_scores` | 6 actions ALLOW/WARN/DELAY/TRUSTED_CONFIRM/HOLD_FOR_REVIEW/DECLINE; 9 states; trigger makes `feature_snapshot`, `payer_score`, `reason_codes`, `policy_hash` immutable; `payment_events` append-only; policies maker≠checker, one ACTIVE per tenant; one CHAMPION model per kind |
| 06 risk/consortium | `mobile_risk`, `revoked_mobiles`, `consortium_identifiers`, `consortium_signals`, `consortium_links`, `consortium_clusters`, `mule_features`, `mule_scores` | consortium keyed by `net_id` (network-wide pseudonymous ID); links ordered `net_id_a < net_id_b` |
| 07 alerts/cases | `alerts` (dedupe per tenant), `cases`, `case_notes`, `case_events` (append-only) | case statuses NEW → … → CLOSED_*; optimistic `version` |
| 08 holds/SOP | `holds`, `hold_events` (append-only), `hold_explanations`, `lea_instructions`, `notices`, `sop_breaches` | hold = SOP lien; scope AMOUNT/ACCOUNT; 9 states; maker/checker/second approver; many due-date columns (`notify_due_at`, `explanation_due_at`, `decision_due_at`, `auto_release_at`, `max_expiry_at`, `next_deadline_at`); 8 breach kinds |
| 09 complaints/traces | `complaints`, `traces`, `trace_recommendations` | trace strategies HAIRCUT/FIFO/LIFO; traces scoped by `requested_by_tenant_id` |
| 10 investigator | `ai_drafts`, `str_reports`, `ncrp_reports` | STR maker≠checker; filings are simulated |
| 11 system | `jobs`, `outbox`, `idempotency_keys`, `audit_log` | job queue with lease (`locked_until`) and active-dedupe unique index; audit log is a per-tenant hash chain (`seq`, `prev_hash`, `hash`), append-only |
| 12 RLS/grants | — | see below |
| 13 cron | — | `prahari-tick` every minute (signed `pg_net` POST to `app_config['tick'].url`, secret from Vault), daily partition creation, daily purge of `request_nonces` (>1 day) and expired `idempotency_keys` |
| 14 auth lookups | — | `memberships_for_user(uuid)`, `api_client_by_prefix(text)`: SECURITY DEFINER, pre-tenant lookups, `search_path=''` |
| 15 hardening | — | RLS on `models`, `request_nonces`, `app_config`; consortium signal insert requires consortium/platform scope and matching reporting tenant |
| 16 evidence | `evidence_files` | quarantine pipeline states UPLOADED → … → APPROVED/REJECTED; 10 MiB max; 4 allowed MIME types |
| 17 revocation | `revoked_tokens`, `revoked_user_sessions` | durable JWT revocation |

### RLS model
- 34 tenant tables + `evidence_files`: `FORCE ROW LEVEL SECURITY`, policy `tenant_id = current_tenant()`
  for both `using` and `with check`, applied to `prahari_api` and `prahari_worker`.
- `scope='network'` lets the worker read all `transactions`/`accounts` and insert `trace_recommendations`
  (cross-bank golden-hour trace simulation).
- Consortium/feed tables: only consortium/network/platform scope. Banks use
  `consortium_lookup(bytea[])` (SECURITY DEFINER, max 500 IDs).
- `jobs`/`outbox`: worker full access; API **insert only** (matching tenant).
- `audit_log`: own tenant, or `tenant_id is null` under platform scope.
- Grants: select/insert/update on all tables; update revoked on the 4 append-only tables; delete only
  for worker on `jobs`, `idempotency_keys`, `request_nonces`, revocation tables.

### Seed (`supabase/seed.sql`)
5 fixed-UUID tenants: PLATFORM, PRHUB (consortium hub), PRBA, PRBB, PRBC (fictional banks), plus the
tick URL in `app_config`. No users, no PII.

### Observations
- `jobs`/`outbox` give `prahari_api` an INSERT policy but no SELECT policy. Under RLS,
  `INSERT … RETURNING` needs a SELECT policy, so API-side enqueue code must not use `RETURNING`
  (check in adapters).
- Partitions exist only from the previous month to +2 months. Inserting a transaction or decision
  older than the previous month (e.g. historical scenario backfill), or running without `pg_cron`
  for months, fails: there is no default partition.
- `request_nonces` purge keeps 1 day; the app TTL is 600 s, so the window is safe.
- `traces` has no `tenant_id` column, so the generic tenant-isolation loop excludes it and it has
  its own policy.

---

## 2. Infrastructure, CI and scripts

### docker-compose.yml
- `redis` (always on): `redis:7-alpine`, no persistence, read-only rootfs, 64 MB tmpfs.
- Profile `app`: `postgres:16-alpine` (plain Postgres: **no pg_cron/pg_net/Vault**), `api`, `worker`
  (`python -m prahari.workers.runner`), `web` (Next.js on :3000, talks to `http://api:8000` internally).
- Profile `clamav`: `clamav/clamav:1.4` on :3310.
- All ports bound to 127.0.0.1; all app containers `cap_drop: ALL`, `no-new-privileges`, memory/CPU caps.
- Backend `.env` is optional (`env_file required: false`); the web container uses `web/.env.example` as its env file.

### CI (`.github/workflows/ci.yml`)
| Job | What it does |
|---|---|
| `quality` | backend fmt/lint/mypy, bandit + pip-audit, `poe cov` (coverage gates), OpenAPI drift check (`docs/openapi.json` must match the export), SBOM |
| `ai-security` | `ai/`: ruff, mypy, bandit (no pickle), pip-audit, pytest |
| `web-security` | `npm audit --omit=dev --audit-level=high`, `npm run check` (tsc/eslint/vitest), `next build`, Playwright E2E (uses the backend venv as an API harness) |
| `docker` | builds onnx and no-onnx backend images and the web image, checks non-root user/healthcheck/config loading; boots compose Postgres+Redis, applies migrations with the standalone script, writes a throwaway `backend/.env` from `gen_keys.py`, starts api/worker/web and requires `/health/ready`, `/version`, `/openapi.json`, web `/signin`, all 5 services running |
| `integration` | real Supabase CLI Postgres (`supabase start` + `db reset`), live Redis service, `pytest -m "integration or api or redis or e2e"`, then a live ClamAV container for `-m clamav` |
| `dast-baseline` | plain Postgres + Redis services, standalone migrations, uvicorn on loopback, OWASP ZAP baseline (`zap-baseline.py`) against `/openapi.json`; fails if ZAP finds nothing scanned or reports failures; uploads report |
| `secrets` | `detect-secrets-hook` over all tracked files against `.secrets.baseline` (paths are normalised per OS by detect-secrets, so the Windows-style keys work on Linux), plus Gitleaks |

Other workflows: `ticker.yml` (every 5 min, signed POST to `PRAHARI_TICK_URL`; backup to pg_cron),
`keepalive.yml` (pings the health URL every 3 days to keep the free Supabase project awake).
Dependabot covers GitHub Actions and backend `uv`, but **not `ai/` (uv) or `web/` (npm)**.

### backend/scripts
- `apply_migrations_standalone.py`: for plain Postgres (compose/DAST). Creates stub `extensions`,
  `vault` (plain-text `vault.secrets` + `decrypted_secrets` view), `supabase_migrations` schemas and the
  `anon`/`authenticated`/`service_role` roles; strips `create extension pg_cron|pg_net` and
  `select cron.schedule(` lines; tracks versions in `supabase_migrations.schema_migrations`;
  local hosts only; applies the seed every run.
- `set_db_role_passwords.py`: `ALTER ROLE … LOGIN PASSWORD` for api/worker/readonly (string-quoted
  literal, since ALTER ROLE can't take bind parameters); local-only unless two explicit flags.
- `gen_keys.py`: prints fresh base64 32-byte keys (PII keyring `k1`, blind index, consortium HMAC `c1`,
  API key pepper, cursor signing, tick secret, metrics token, DB passwords).
- `create_vault_secret.py`: upserts `prahari_tick_secret` in Supabase Vault (local-only unless flagged).
- `dev_create_users.py` / `dev_login.py`: create 6 synthetic Supabase Auth users and memberships
  (PRBA analyst/nodal/compliance/admin, PRHUB operator, PLATFORM admin), and fetch a JWT for one.
- `export_openapi.py`: builds the app with dummy keys and writes `docs/openapi.json` (sorted keys).

### Root scripts
- `scripts/generate_sbom.py`: minimal CycloneDX 1.5 from `backend/uv.lock`, `ai/uv.lock`, `web/package-lock.json`.
- `scripts/run_live_load_test.py`: starts the app on :8019 with **in-memory fakes from `tests/factories`**
  (auth, payments, cases, holds, investigator, trace, feature store), measures 7 GET endpoints, then runs
  Locust headless against `POST /v1/payments/score` (20 users, 10 s). The Locust path is Windows-only
  (`.venv/Scripts/locust.exe`).

### Observations
- With the compose/standalone path there is no pg_cron, so partitions are never extended, nonces and
  idempotency keys are never purged by cron, and the DB tick never fires. Partitions run out about
  2 months after migration. (The app's own retention job may cover purges; see §5.)
- The standalone script's Vault stub stores the tick secret in plain text. That's fine for local/CI, but
  the script must never be pointed at a real environment (it refuses non-local hosts).
- The published perf/Locust evidence (`evidence/locust_*`, "593/593 HTTP 200") measures the API with
  **in-memory repositories**, so it excludes Postgres and Redis latency entirely.

---

## 3. Backend foundation: `core/`, `settings.py`, `main.py`

### core/
| Module | Contents |
|---|---|
| `clock.py` | `Clock` protocol; `SystemClock` (the only place that calls `datetime.now`), `FrozenClock`, `MutableClock`, `OffsetClock` (demo clock offset ≥ 0) |
| `ids.py` | `new_id()` → UUIDv7 via `uuid_utils`, as stdlib `UUID` |
| `money.py` | `Paise` NewType; `as_paise`, `rupees_to_paise` (string parse, no floats), `format_inr` (Indian grouping `₹1,23,456.78`), `largest_remainder_allocate` (exact-sum integer split, ties → earlier index) |
| `timeutil.py` | `IST`; `DayCounting` (CALENDAR_DAYS_IST / ELAPSED_24H); `deadline()` (calendar mode = 23:59:59.999 IST on day+n); `notice_due()` (digital: +N min; else end of next IST day) |
| `errors.py` | `PrahariError` hierarchy, each with `code`/`http_status`/`title` → RFC 9457 problem+json (422 validation/SOP/policy/unknown-evidence, 401, 403, 404, 409 conflict/idempotency/state, 413, 429, 503, 500) |
| `pagination.py` | `Page[T]`; HMAC-SHA256-signed keyset cursor `(created_at, id)`, 50 default / 200 max |
| `crypto.py` | `normalise()` per identifier type (mobile → `+91XXXXXXXXXX`, VPA lower-case, account `IFSC:number`, device lower-case); `AesGcmKeyring` (wire format `kid_len‖kid‖nonce12‖ct+tag`, multi-key decrypt, `rewrap`, optional AAD); `BlindIndexer` (bank-local HMAC of `TYPE:normalised`); `ConsortiumHasher` (cross-bank HMAC with key IDs → `net_id`); `KeyProvider` protocol + `StaticKeyProvider` |
| `logging.py` | structlog JSON; contextvars for request_id/tenant/principal type; `redact_pii_processor` runs last (field-name denylist + regexes for JWT, API keys, Bearer, PAN, email, VPA, mobile, 9–18 digit runs); `emit_security_event` (also bumps a Prometheus counter) |
| `metrics.py` | Prometheus histograms/counters/gauges: score latency + stages, decisions by action, degraded decisions, feature-store errors, job counts/depth/lag, sweeper lag, active holds, SOP breaches, trace duration, HTTP requests, rate limited, security events |

### settings.py
Pydantic-settings, case-sensitive, reads `.env`. Main groups: env/HTTP (ENV dev/test/demo/prod, CORS,
`ENFORCE_HTTPS`, trusted proxy CIDRs), DB URLs (separate api/worker roles), Redis + feature-store impl
and timeouts, `SCORE_BUDGET_MS` (80), `DECISION_PERSIST_MODE` (sync/async), Supabase Auth (JWKS URL,
issuer, audience, HS256 secret fallback, privileged MFA), key provider (`env`/`vault`/`kms`) and the env
keys, worker polling, rate limits (+ `RATE_LIMIT_FAIL_CLOSED`), body limits, config paths,
`PAYER_MODEL_PROVIDER` (yaml/onnx), evidence storage + ClamAV, OTLP.
Prod invariants (only when `ENV=prod`): no env keys unless break-glass flag, MFA and HTTPS cannot be
disabled, no clock offset, no `http://` CORS origins or public URL; Vault must be https.

### main.py (`create_app`)
- Lifespan builds the key provider, DB engine and Redis client lazily (tests pre-seed `app.state.*`),
  and optionally runs the job worker in-process (`RUN_INPROCESS_WORKER`).
- Middleware (outermost first): RequestId → Timing → SecurityHeaders (HSTS in prod) → TrustedProxy/HTTPS
  → BodyLimit → CORS.
- 15 routers always; `dev_scenarios` only when `ENV` is `dev` or `demo`. OTel only if an OTLP endpoint is set.

### Observations
- `ENV` defaults to `"dev"`. A deployment that forgets `ENV=prod` silently skips every prod invariant
  **and** mounts the dev-scenarios router.
- CORS is the innermost middleware, so 413 (body limit) and HTTPS-enforcement responses produced by
  outer middleware carry no CORS headers; browsers report them as CORS errors rather than 413/4xx.
- `logging`: `"name"` is in the sensitive-field denylist, so any structured field called `name`
  (e.g. a job or rule name) is always redacted; the 9–18-digit regex also redacts epoch-second
  timestamps inside strings. Over-redaction, not a leak.
- `pagination`: cursors are not bound to tenant, endpoint or sort order. Reusing a cursor on another
  list only changes the start position (RLS still scopes rows), so it's harmless.
- `AesGcmKeyring` supports AAD; whether callers bind ciphertext to its row/column (to stop ciphertext
  swapping between rows) depends on the adapters (see §6).

---

## 4. Domain (`domain/`): pure business rules

| Module | What it decides |
|---|---|
| `enums.py` | Every enum mirrors a DB CHECK constraint (tenant kinds, roles, rails, actions, states, hold/case/alert/trace/draft/report/job states, …) |
| `authz.py` | 38 permissions; role → permission matrix; `Principal`; machine-scope ceilings per issuer tenant kind (platform = all, hub = consortium only, bank = `BANK_MACHINE_SCOPES`); `evaluate_authorization(actor, action, resource, context)` → 200/403/404: action → permission map, aal2 MFA for privileged roles, cross-tenant → 404, separation of duties (no self-role edits, NODAL ⟂ COMPLIANCE, maker≠checker for AI drafts, policies, STR, evidence approval), restricted cases need assignment or a supervisory role, model registry needs PLATFORM_ADMIN. `dev:scenarios` only in dev/demo/test for bank/platform admins |
| `payments.py` | Payment state machine S8.1. Initial state from action/obligations: DECLINE→DECLINED, HOLD_FOR_REVIEW→UNDER_REVIEW (+review SLA), TRUSTED_CONFIRM→AWAITING (+expiry, optional delay), DELAY→DELAYED (default 3600 s), else APPROVED. Transitions: DELAYED (cancel before release / release at deadline), AWAITING (confirm → DELAYED or APPROVED, reject → DECLINED, expire), UNDER_REVIEW (analyst release/decline), APPROVED (executed/failed). Each returns a side-effect tag (`notice.*`, `webhook.*`, `features.record_executed`) |
| `policy.py` | Policy DSL: thresholds (`$name` references), rules `when`→`then` with `all`/`any`/`not` and 11 operators over 29 typed facts; effects = action or obligation (WARN/DELAY/TRUSTED_CONFIRM) + delay + reasons (or model reasons). Evaluation fires **all** rules, takes the highest-precedence action (ALLOW<WARN<DELAY<TRUSTED_CONFIRM<HOLD_FOR_REVIEW<DECLINE) and the max delay; TRUSTED_CONFIRM without an effective trusted contact → DELAY+WARN with `app_lag_seconds`; degraded mode escalates amounts ≥ `allow_below_paise` to `else_action`. Policy hash = SHA-256 of canonical JSON |
| `scoring.py` | `BaselinePayerModel`: logistic over 12 boolean indicators (first-time payee, amount z≥3, liquidity event 72 h, active call, screen share, remote access, new device, night 23–05 IST, senior high value, velocity 1 h, new payees 7 d, 24 h cumulative outflow vs 30-day median). `BaselineMuleModel`: logistic over 8 indicators (young account, fan-in, multi-bank fan-in, pass-through, short dwell, declared-profile mismatch, dormant reactivation, new device before burst). Bands: ≥0.65 HIGH, ≥0.35 MEDIUM. `fuse_payee_risk`: max of local score, consortium prior, mobile-risk prior, revoked mobile (0.95); a CLEARED consortium level is ignored when a local score exists |
| `features/schema.py` | Feature schema `fs-1` (23 nullable fields: payer velocity, Welford log-amount stats, 30-day median outflow, liquidity flag, payee edge and payee risk signals) and `MuleFeatureVector` |
| `features/streaming.py` | Exact 1 h/24 h windows + 168-hour-bucket 7 d window; Welford; z-score of `log1p(rupees)` (needs n≥5); FIFO inflow lots (≤200 lots, ≤72 h) for dwell/pass-through; weighted median |
| `holds.py` | SOP debit-hold state machine and deadlines: eligibility (closed/excluded account types, ≥ min amount, amount capped at balance, one ACCOUNT hold per account, justification length); activation deadlines (notice, explanation window 20 d, decision-without-explanation 30 d, max 60 d, retention date); auto-release (`min(start of day r+31 IST, max expiry)`); `compute_next_deadline` per state; approval (approver ≠ proposer; ACCOUNT scope needs a second approver with the configured role, distinct from both); explanation intake (late → keep the old decision due date, or reject by policy); decision (REMOVE→RELEASED, CONTINUE_AND_REPORT→CONTINUED_REPORTED, COMPLY_LEA→LEA_DIRECTED); LEA instructions |
| `sop_config.py` | Pydantic schema of the SOP YAML (`config/sop/rbi_draft_2026_09_11.yaml`): min ₹1,000, excluded NODAL/POOL/ESCROW/SPECIAL_PURPOSE, calendar-day IST counting, 5-minute digital notice, windows 20/10/30 days, auto-release day 31, max 60 days, retention 5 y from hold / 10 y from closure (MAX) |
| `cases.py` | Alert dedupe key `kind:subject:IST-date`; severity → priority (CRITICAL=1 … LOW=4) → SLA hours (2/8/24/72); mule score → severity (≥0.85/0.70/0.55); closed-case guard |
| `consortium.py` | Signal weights (CONFIRMED 0.85, SUSPECT 0.45, VICTIM_PAYEE 0.30, RELEASED −0.45) summed and clamped to [0,1] → CONFIRMED ≥0.8, SUSPECT ≥0.4, WATCH >0.1, else CLEARED if released; Decimal arithmetic. Union-find clustering over SAME_ACCOUNT/SHARED_DEVICE (+FUND_FLOW ≥ threshold) links with stable cluster IDs (majority of previous IDs) and cluster tiers (≥2 confirmed → CONFIRMED_MULE; ≥1 confirmed or ≥3 suspect → SUSPECT) |
| `audit.py` | Hash chain `sha256(prev_hash ‖ canonical_json(body))`, genesis = 32 zero bytes; `verify_audit_chain` checks seq continuity, prev-hash and entry hash |
| `evidence.py` | Upload validation: filename sanitising (no `..`, NUL, paths), magic-byte MIME sniffing (PDF/PNG/JPEG/UTF-8 text; rejects executables, archives, PostScript, script-bearing PDFs, HTML/SVG/script text), extension must match MIME, declared type must match or be octet-stream, 10 MiB max, SHA-256; downloads only when APPROVED |
| `investigator.py` | Evidence IDs `EV:<KIND>:<id>` (12 kinds); every draft claim must cite known evidence IDs; draft review DRAFT→APPROVED/REJECTED; STR maker≠checker; synthetic (explicitly non-official) STR and NCRP JSON payload builders |
| `trace.py` | Golden-hour taint tracer: event-driven (credits before debits at equal timestamps), strategies HAIRCUT (pro-rata), FIFO, LIFO; bounds 72 h, 6 hops, 500 nodes, 200 debits/node, follow ≥ ₹100; exit rails (ATM/card) end the trail; recommendations where recoverable (= min(tainted, current balance)) ≥ ₹1,000, ranked by recoverable, hop, arrival. Conserves paise: seed = remaining + exited + untraceable + dropped |

### Observations
- **BUG** `holds.compute_retention_until`: `date.replace(year=year + N)` raises `ValueError` for a hold
  placed (or an account closed) on **29 February**, so activation would fail with a 500. The next
  trigger date is 2028-02-29.
- **SOP config keys with no effect** (validated but never read anywhere in `src/`):
  `account_level.requires_second_approval` (ACCOUNT holds *always* need a second approval),
  `timezone` (IST is hard-coded), `continuation_wait_days`, `reference_date_source`,
  `grievance_resolution_days`. Changing them in the YAML silently does nothing (R21).
- `authz.evaluate_authorization` fails **closed** for unknown action strings (fixed 2026-12-13): an
  action missing from `_ACTION_REQUIRED_PERMISSION` returns 403 `Unknown action`, so a typo in a
  caller's action name can no longer authorize anyone.
- `policy`: rule values are type-checked against `FACT_TYPES` at compile time (`_check_value_type`,
  fixed 2026-12-13), so a rule like `{"fact": "txn.rail", "op": "gt", "value": 5}` is rejected when
  the draft is saved instead of raising `TypeError` on every scoring call.
- `consortium.aggregate_identifier_risk` sums **every** signal, including repeats from the same bank,
  so one bank sending two MULE_SUSPECT signals (0.45+0.45) makes an identifier CONFIRMED_MULE
  network-wide (whether the repository dedupes per bank is checked in §6).
- `holds.compute_explanation_intake` also accepts explanations in UNDER_REVIEW, and each on-time one
  resets `decision_due_at` to received+10 days. Repeated explanations can keep pushing the decision
  deadline out (still capped by max expiry).
- `trace._enqueue_debits` marks the node as fetched up to the horizon even when the 200-debit limit
  was hit, so later debits are silently ignored without setting `truncated`.
- `evidence.sniff_mime_type` scans raw PDF bytes for `/js`, `/launch`, etc. Markers inside compressed
  object streams are invisible (ClamAV is the second line), and the bare `/js` substring may reject benign PDFs.
- `scoring._payee_reasons` reports a revoked mobile as `PAYEE_CONSORTIUM_CONFIRMED`, a misleading reason code.
- `payments`: UNDER_REVIEW gets a `next_deadline_at` (review SLA) but the state machine has no
  deadline event for UNDER_REVIEW; how the sweeper treats it is checked in §6.

## 5. Ports and application layer

### Ports (`ports/*.py`)
Protocols plus frozen DTOs only: `auth`, `workers` (job queue), `feature_store`, `payments`,
`ingest`, `holds`, `cases`, `investigator`, `trace`, `consortium`, `evidence`. No logic. Every
repository Protocol takes `tenant_id` explicitly; the adapters open `tenant_tx` themselves.

### Application (`application/`)
| Module | What it does |
| --- | --- |
| `admin_auth.issue_api_client` | Key `prk_{live|test}_<8 alnum>_<32 base62>`. Stores HMAC-SHA256(pepper, full key) and the AES-GCM-encrypted 32-byte signing secret (no AAD). Returns the raw key and secret once. |
| `authz.authorize` | Wraps `domain.authz.evaluate_authorization`. Denials emit a security event and raise 404 or 403. |
| `key_rotation.rotate_pii_keys` | Re-wraps every `needs_rotation` ciphertext in 7 tables, one `tenant_tx` per tenant. Tenant AAD is used except for `api_clients.signing_secret_enc`. Writes one audit entry per tenant. Idempotent; has a dry-run mode. |
| `retention.run_archive_dry_run` | **Counts only, deletes nothing.** Since 2026-12-13 it takes the worker's `RetentionPolicy` and counts with the purge's own predicates: expired idempotency keys, nonces past `RETENTION_NONCE_HOURS`, published outbox past `RETENTION_OUTBOX_DAYS` (7d), SUCCEEDED/DEAD jobs past `RETENTION_JOBS_DAYS` (14d) by `finished_at`, expired revoked tokens. Audit and hold events are kept forever. |
| `cases.service` | `MuleMonitorService.evaluate_account` computes mule features, scores them and upserts the evaluation (alerts and cases live in the repo). `CaseManagementService` is a thin pass-through for alerts, cases, notes, assign and close (optimistic `version`). |
| `consortium.service` | `parse_net_id_hex` accepts only 64-hex input. Supports share signal and links, batch lookup (max batch from the domain), cluster recompute, and keyset-paginated cluster list with a signed cursor. |
| `evidence.service` | Upload flow: case check → validate → put in quarantine → record → SCANNING → **synchronous** scan inside the request. Outcomes: clean→promote to APPROVED; infected→delete + REJECTED; scanner unavailable or raising→stays QUARANTINED (fail-closed). Manual verdict needs `evidence.scan` authz. Download only when APPROVED. |
| `holds.service` | Thin pass-through to `HoldsRepository`; the SOP logic lives in domain and repo. |
| `trace.service` | Complaint creates complaint + trace (the job runs later); recommendations accept/reject; graph neighbourhood. |
| `ingest.service` | Customers, accounts, VPAs, liquidity events, transactions (single and batch in chunks of 200). PII uses AES-GCM with the tenant AAD; `BlindIndexer.digest` normalises before hashing. Account refs are `IFSC:number`. A txn_ref replay with a different payload hash is a conflict. `RiskFeedService` handles platform-wide mobile-risk and revoked-mobile feeds keyed by consortium `net_id`. |
| `ingest.seeder` | Deterministic Faker (`en_IN`) seeding through `IngestService`. Names are prefixed `[SYNTHETIC]`, emails use `example.test`, IFSC is `<bank>0000001`. |
| `investigator.generator` | Sanitises the analyst question (regex injection filters, 1000 chars). Tries the `ai.investigator` LangGraph agent by inserting the repo root into `sys.path`. On any exception, or if the agent returns no claims, it falls back to a deterministic draft with one claim per evidence item (max 8), each citing its evidence id. |
| `investigator.service` | Bundle, drafts, review, STR create/approve, NCRP, audit list and verify. Review and STR require `actor.user_id` (human). |
| `payments.scoring_service` | The hot path. Idempotency by `txn_ref` + request SHA-256 → load payer context → payee bidx/net_id → features (degraded flag) → payer model + payee fusion → active policy (cached by content hash) + shadow diff log → initial schedule → `save_decision_atomic` (decision, event, audit, outbox) → feature-store attempt → metrics. `_apply_transition` uses optimistic `version`; EXECUTED updates feature-store counters. Trusted confirmation compares the confirmer's mobile bidx with the active contact. |
| `payments.admin_service` | Customer controls: kill switch, trusted contact and payee whitelist, each with a 24h cooling period. Policy lifecycle: DRAFT → simulate (replays the last 200 snapshots) → PENDING_APPROVAL → approve (approver ≠ creator) → ACTIVE, plus SHADOW. Model registry: register, then promote to CHAMPION (non-builtin models need a sha256). |
| `scenarios.runner` | Three in-memory demo scenarios (`digital_arrest`, `mule_ring`, `kirana_fp_guard`) built from domain functions and YAML models. They never touch the DB or API. |

### Observations (application)
- **Hexagonal leak (R17)**: `application/ingest/service.py` and `ingest/seeder.py` import request and
  response DTOs from `prahari.api.schemas.ingest`, so the application layer depends on the API layer.
- ~~**Retention is report-only**~~ *Resolved 2026-12-12:* the worker now runs `PostgresRetentionPurger` (`adapters/db/repositories/retention_repo.py`, migration `20261212120000`) on `request_nonces`, `idempotency_keys`, `outbox`, `jobs` and `revoked_tokens`.
- `scoring_service._resolve_payee_hashes` (*Resolved:* an ACCOUNT payee now requires an IFSC, every identifier uses the keyed blind index, and a payee with no identifier is rejected; see `tests/unit/test_payee_identity.py`). At the snapshot:
  - An ACCOUNT payee with no IFSC is hashed as **`PRBA0000001:<number>`**, a hard-coded bank. Lookups for payees at any other bank hit the wrong blind index (R1).
  - The last fallback (`payee_kind` MOBILE without `payee_mobile`, or any other kind) uses **unkeyed SHA-256** of the raw account number or VPA. That value is brute-forceable and lands in `payment_decisions.payee_bidx` (R13). If neither identifier is present, every such payee collapses onto `sha256(kind)`, which breaks `first_time_payee` and whitelists. Whether the API schema makes this branch reachable is checked in §6.
- `score_payment` checks idempotency before `save_decision_atomic`. Two concurrent requests with the same `txn_ref` and **different** payloads: the loser gets `created=False` and returns the winner's body as a replay instead of a 409, unless the repo re-checks the hash (§6).
- `record_payment_attempt` and `record_payment_executed` run after commit. If they fail, the client gets a 500 but the decision is saved, and the retry is served as a replay, so velocity features miss that payment.
- `PolicyAdminService`:
  - `shadow_policy` has no state guard: DRAFT, unapproved or ACTIVE policies can all move to SHADOW. A DRAFT moved to SHADOW can never reach PENDING_APPROVAL, because `simulate` only promotes from DRAFT. The "activator == creator" check is dead code (`# pragma: no cover`).
  - `simulate_policy` replays with hard-coded facts (`hour_ist=12`, `channel=MOBILE_APP`, no age, no session signals, `kill_switch_on=False`, …), so the reported `changed_count` is an approximation that the UI shows as fact.
- `evidence.service`:
  - Blob moves (promote/delete) and DB updates are not atomic. A crash in between leaves an orphaned blob or a record whose `storage_key` points at the wrong store.
  - Manually rejecting an already-APPROVED file calls `delete_quarantined` while the blob sits in the approved store, so the approved copy is never deleted (download is still blocked by status).
  - The ClamAV scan runs inside the HTTP request, which goes against R19, the rule that side effects run in jobs.
- `investigator.generator` mutates `sys.path` at runtime, and its `except Exception` hides every agent failure behind a warning log. In the container (non-editable install) `parents[5]` is `/app/.venv/lib`, so the LangGraph path is never used there: the deterministic fallback always runs.
- `scenarios.runner` hard-codes a consortium key (`b"\x31"*32`) and uses `uuid4` for IDs. It is fine for a demo but lives under `src/`. The `role_check` parameter is ignored.
- *Correction:* the §5 worry about concurrent `txn_ref` races does not apply. `payments_repo.save_decision_atomic`
  re-checks the request hash when the conflicting row wins, and raises 409.

## 6. Adapters

### DB plumbing
- `db/engine.py`: asyncpg engine. API uses `DATABASE_URL`; the worker uses `WORKER_DATABASE_URL`. Pool settings come from Settings; `application_name` is tagged.
- `db/uow.py`: `tenant_tx`, `network_tx`, `consortium_tx`, `platform_tx` and `system_tx`. Each runs `set_config('app.tenant_id' / 'app.scope', …, true)` inside `engine.begin()`. `system_tx` uses scope `tenant` with an empty tenant id.
- `db/audit.py`: `append_audit_entry` takes `pg_advisory_xact_lock(hashtext('audit:<tenant|platform>'))`, reads the previous `(seq, hash)` and inserts the row with the SHA-256 chain hash.
- `db/tables.py`: Core mirror of the migrations (checked by the parity test). Notable: `case_notes.body`, `ai_drafts.content` and `evidence_files.original_filename` are plaintext.

### Repositories (`db/repositories/`)
| Repo | Highlights |
| --- | --- |
| `idempotency_repo` | `INSERT … ON CONFLICT DO NOTHING RETURNING`, then compare hash: CONFLICT, IN_PROGRESS or REPLAY. |
| `auth_repo` | Pre-tenant lookups go through `SECURITY DEFINER` RPCs (`memberships_for_user`, `api_client_by_prefix`). Also handles API client create/revoke, memberships, Postgres nonce store and the token/session revocation store. |
| `ingest_repo` | Upserts use `(xmax = 0)` to detect inserts; account balance only moves forward in time. Transactions use a `transaction_refs` idempotency row plus the transaction, a balance update and a `transaction.ingested` outbox row. Risk feeds are bulk upserts. |
| `payments_repo` | `save_decision_atomic` writes ref, decision, event, shadow scores, outbox and audit in one tx. `transition_decision` uses an optimistic `version`. Also customer controls, policies (activating retires the previous ACTIVE/SHADOW) and the model registry (promote retires the previous CHAMPION of the same kind). |
| `holds_repo` | Full SOP hold engine. Propose/approve/second-approve/reject/explanation/decide/LEA, each with event + audit. Notices are rendered, encrypted and queued with a `hold.notice_due` outbox row. Also `sweep_due_holds`, STR compliance check, MIS and breaches. |
| `cases_repo` | Mule eval upserts features and score; if severity ≥ threshold it opens a case (counter `CASE-000001`) and an alert (dedupe key), plus outbox. Manual case create/assign/note/close (close of a confirmed mule without an STR schedules `str.check_due` +7d). |
| `consortium_repo` | `share_signal` inserts the signal, re-aggregates **all** history for the net_id, upserts the identifier and links, and writes outbox + audit. `recompute_clusters` loads the full graph and runs DSU in a thread. Lookup goes through the `consortium_lookup` RPC. |
| `trace_repo` | Complaint + trace + outbox + audit. `execute_trace` runs in `network_tx`: it loads seeds by RRN, **every completed network transaction since the earliest seed and every account**, and runs the trace in a thread; it writes recommendations, sets the trace DONE and the complaint TRACED. Accepting a recommendation inserts a PROPOSED hold. The neighbourhood graph is BFS within the tenant only (≤200 nodes / 400 edges). |
| `investigator_repo` | Evidence bundle built from alerts, decisions, mule features/score, the last 20 txns, holds, hold events, notes and the SOP rule. Drafts are validated against evidence ids; review uses maker-checker. STR draft→approve; NCRP is `SUBMITTED_SIMULATED`. Audit list and chain verify (loads the whole chain into memory). |
| `evidence_repo` | Metadata CRUD plus an audit row on every status change. |
| `partitions_repo` | `PostgresPartitionMaintainer.ensure()` calls the `ensure_monthly_partitions` SECURITY DEFINER function for both partitioned parents as the worker role; the worker runs it throttled (first tick, then ≤ every 6h). |
| `workers_repo` | Job enqueue with partial-unique `dedupe_key`; claim with `FOR UPDATE SKIP LOCKED`, a 60s lease and `attempts+1`; reclaim expired leases; success/failure/DEAD. Outbox relay creates one job per subscriber and marks the event published in the same tx. The payment deadline sweeper handles DELAYED and AWAITING_TRUSTED_CONFIRMATION. |

### Feature stores (`features/`)
- `resilient`: primary (Redis) within `FEATURE_STORE_TIMEOUT_MS` (25ms), then fallback (Postgres) within 2× that, then an empty `FeatureSchemaFs1` with `degraded=True`. Writes are best-effort on the primary only. Mule features always come from the fallback.
- `postgres_store`: computes velocity from `payment_decisions` and Welford/median from settled debits (90d). Payee signals come from `payee_edges`, accounts/VPAs, `mule_scores`, the `consortium_lookup` RPC, `mobile_risk` and `revoked_mobiles`. Mule vector uses 90d transactions with FIFO dwell.
- `redis_store` + `lua/features_v1.lua`: one EVALSHA reads velocity (zset 24h + hourly 7d hash), Welford, payee edge, mule cache, consortium cache and mobile-risk cache. Writes are Lua for attempt/executed, plus `set_*_cache` and HLL helpers.
- `memory`: an in-process copy for tests and demos (unbounded).
- `redis_client`: `BlockingConnectionPool` with bounded retries and `RedisPoolManager.reconnect`.

### Auth, crypto, models, notify, storage
- `auth/nonce_store`: Redis `SET NX EX` as a pre-filter; the Postgres insert decides. `auth/token_revocation`: Redis + durable store; fail-closed on durable error. `auth/rate_limit`: GCRA Lua on Redis, with a bounded in-memory LRU fallback or fail-closed.
- `crypto/providers`: Env, Vault KV v2 (sync HTTP at startup) and KMS envelope (needs an injected client). All fail closed.
- `models/yaml_loader`: YAML baseline payer and mule models plus the default policy. `models/ai_bridge`: optional ONNX payer model from `ai/` with fallback to the YAML baseline.
- `notify/notices`: sandboxed Jinja2 with `StrictUndefined`, front-matter version and sha256, falls back to the `en` template; account number masked. `notify/webhook`: HTTPS-only outside dev; SSRF blocks private, loopback, link-local and reserved IPs; `t=…,v1=` HMAC signature; no redirects.
- `storage/local_evidence`: quarantine and approved directories with a path-containment check. `FailClosedMalwareScanner` order: EICAR check → clamd INSTREAM → `clamscan` CLI → (dev-only signature fallback) → UNAVAILABLE.

### Observations (adapters) — verified against the code
- **BUG (high) — Redis feature caches are never populated.** `RedisFeatureStore.set_mule_cache`, `set_consortium_cache`, `set_mobile_risk_cache`, `set_liquidity_last`, `set_median_daily_30d` and `set_payee_edge_cache` are called **only from tests**. Under the default `FEATURE_STORE_IMPL=resilient` with Redis configured, live scoring therefore never sees payee consortium level, mobile risk, revoked mobile, local mule score, payee account age/type, whitelist status, liquidity events or median outflow. It also reports `degraded=False`, so nothing flags the gap. **FIXED (uncommitted, 2026-12-08):** `ResilientFeatureStore` now reads these reference signals from Postgres (`read_reference_signals`) concurrently with Redis and marks the result `degraded` if that read fails; the Redis `set_*_cache` helpers are no longer on the scoring path.
- **BUG (high) — `payee_edges` is never written by payments or ingestion.** Only `whitelist_payee` inserts into it. `PostgresFeatureStore.record_payment_attempt/executed` are no-ops whose docstrings claim the edges are written "in the same UoW"; they are not. On the Postgres path (Redis down or slow, or `FEATURE_STORE_IMPL=postgres`), every payee is `first_time_payee=True` (a whitelisted payee too, since `payment_count=0`), and `new_payees_7d` counts only whitelisted payees. **FIXED (uncommitted, 2026-12-08):** `transition_decision` upserts `payee_edges` in the EXECUTED transition transaction.
- **BUG (high) — LEA holds never expire.** `holds_repo._row_to_view` hard-codes `lea_valid_until=None`; there is no such column, and the value lives in `lea_instructions.valid_until`. `apply_lea_instruction` sets `next_deadline_at = valid_until`, but when the sweeper reaches it the LEA_DIRECTED branch sees `None`, does not release, and recomputes `next_deadline_at=None`. The hold then stays LEA_DIRECTED forever. `mark_notice_delivered` and `record_explanation` also wipe the LEA deadline the same way.
- **BUG (medium) — duplicate SOP breaches.** If a hold notice is not delivered by `notify_due_at`:
  - `compute_next_deadline` keeps returning that past `notify_due_at`, so every sweeper tick re-selects the hold and inserts another `NOTICE_LATE` breach and metric increment until delivery.
  - `decision_breach_recorded` is never persisted (also hard-coded `False` in `_row_to_view`), so any later sweep of an UNDER_REVIEW hold past `decision_due_at` records `DECISION_LATE` again.

  MIS `open_breaches_count` is inflated as a result.
- **BUG (medium) — fabricated metric (R1).** `trace_repo.execute_trace` calls `TRACE_DURATION_SECONDS.observe(0.01)`, a constant rather than the measured duration.
- **R20 gaps:**
  - The policy lifecycle (`upsert_policy` / `update_policy`) and the model registry (`create_model` / `promote_model`) write **no audit entry and no event**.
  - An auto-opened mule case writes a `case_events` row but no audit entry.
  - `add_case_note` writes no audit entry, falls back to `tenant_id` as `author_user_id` for machine actors, and allows notes on closed cases.
- Payment UNDER_REVIEW deadlines are never swept (`sweep_due_payments` only covers DELAYED and AWAITING_TRUSTED_CONFIRMATION), so the review SLA is not enforced.
- Job queue:
  - `reclaim_expired_leases` re-queues RUNNING jobs regardless of `attempts >= max_attempts`, and `claim_jobs` does not check attempts. A job that kills the worker, or always overruns the 60s lease, loops forever and never goes DEAD.
  - `mark_job_succeeded` / `mark_job_failed` do not check `locked_by`, so a worker whose lease expired can overwrite the state of the re-claimed run.
  - At-least-once delivery means handlers must be idempotent. `execute_trace` is not: re-running a DONE trace inserts duplicate recommendations, because there is no status guard.
- `sweep_due_holds` processes each tenant in one transaction. One failing hold rolls back that tenant's whole batch and aborts the remaining tenants. Tenants are iterated in a fixed order with a shared limit, so early tenants can starve later ones.
- Concurrency without version checks:
  - `record_explanation`, `apply_lea_instruction` and `mark_notice_delivered` update holds without a `version` predicate (lost-update risk).
  - `update_policy` and `upsert_policy` have no status/version guard. A concurrent approve plus redraft can rewrite an approved policy's content back to DRAFT.
  - `propose_hold`'s "existing ACCOUNT hold" check is not locked.
  - Concurrent mule evaluations can open two cases for the same account.
- `trace_repo.execute_trace`:
  - Loads all network transactions and accounts into memory, so its cost grows with the whole network rather than the trace.
  - The stored `params` (window_hours, max_hops, …) are never passed to `TraceParams`; only `now` and `min_hold_paise` are.
  - `accept_recommendation` hard-codes `existing_active_account_hold=False` and writes a hold event without a hold audit entry.
- `consortium_repo.share_signal` aggregates the identifier's full signal history with no per-bank dedupe. This confirms the §4 finding: one bank sending repeat MULE_SUSPECT signals can raise an identifier to CONFIRMED_MULE for every bank. `recompute_clusters` never clears `cluster_id` for nodes that drop out of the link graph.
- `ingest_repo.upsert_mobile_risk` / `upsert_revoked_mobiles`: a batch with the same mobile twice raises Postgres "ON CONFLICT DO UPDATE command cannot affect row a second time", which surfaces as a 500.
- The idempotency store never honours `expires_at`, and a crash between `acquire` and `complete` leaves the key IN_PROGRESS forever. No code purges `idempotency_keys`, `request_nonces`, `revoked_tokens`, published `outbox` rows or finished `jobs` (`retention` is dry-run only).
- `holds_repo` notice paths decrypt with AAD, and on `CryptoTamperError` retry **without** AAD. That quietly accepts legacy un-bound ciphertexts. The same pattern is in `_row_to_notice`.
- `notify/webhook`:
  - DNS is resolved for the SSRF check and again by httpx, so DNS rebinding can slip through between the two lookups.
  - `socket.getaddrinfo` blocks the event loop (R18).
  - The signature timestamp is the event's `created_at`, not the send time, so retries of old events may fail receivers' freshness windows.
- `notices.NoticeRenderer` ignores the template's `review_status`, so a DRAFT template is sent like an approved one.
- KeyProvider bypass: `RiskFeedService` always hashes with `settings.consortium_keys`, as do services whose `key_provider` is `None`. With `KEY_PROVIDER=vault|kms` this can crash (no env keys) or produce different `net_id`s from scoring; the wiring is checked in §7.
- `ai_bridge` defaults to `require_approved=False`, and ONNX scoring runs synchronously on the event loop with up to a 250ms budget (R18).
- In-memory vs Postgres feature parity differs: `new_device_before_burst` uses device sets in Postgres but a per-txn flag in memory, and the Welford source is executed payments in memory vs settled debits in Postgres.

## 7. API layer (`api/`)

### 7.1 Cross-cutting
- `security.py`: `JwksVerifier` caches keys for 600s, caps refreshes at 3 per 30s, allows only RS256/ES256/HS256, and checks exp/nbf manually with 5s leeway. `_authenticate_machine` checks the HMAC signature before the nonce, then the IP allowlist, then maps scopes to permissions. `_authenticate_human` checks revocation and `user_revoked_before`, then picks a membership using the `X-Prahari-Tenant` header. `current_principal` applies a pre-auth IP rate limit and then a per-principal GCRA limit. `require(*perms)` demands aal2 MFA for privileged roles.
- `idempotency.py` (`run_idempotent`): stores the request hash and response per `Idempotency-Key` and principal.
- `errors.py`: RFC 9457 problem+json. Unknown exceptions return a generic 500.
- Middleware:
  - `body_limit` (pure ASGI; checks Content-Length and also counts streamed bytes)
  - `proxy_tls` (trusts XFF only from trusted networks; enforces HTTPS except on health paths)
  - `request_id`
  - `security_headers` (CSP, HSTS)
  - `timing` (route label, Server-Timing and rate-limit headers)
- `v1/deps_b6.py`: builds the feature store through `workers.bootstrap.build_feature_store`. The payer model is the YAML model or the ONNX bridge, and `require_approved` is set only in prod.

### 7.2 Routers
| Router | Endpoints | Permission(s) | Notes |
| --- | --- | --- | --- |
| `health.py` | `/health/live`, `/health/ready`, `/version`, `/metrics` | none; bearer token for metrics | ready checks DB, Redis and clamd (when configured) |
| `payments.py` | score, outcome, cancel, trusted-confirmation, review, list, get | PAYMENTS_* | score is idempotent on `txn_ref`; the other writes use `run_idempotent` |
| `customers.py` | kill switch, trusted contact (PUT/DELETE), payee whitelist | CUSTOMERS_CONTROLS | only the whitelist uses `run_idempotent` |
| `holds.py` | propose, approve, second-approve, reject, explanations, decide, lea-instructions, list, get, timeline, customer notices, SOP MIS and breaches (JSON/CSV) | HOLDS_*, PAYMENTS_CUSTOMER, REPORTS_READ | CSV cells are protected against formula injection; repo cached on `app.state` with the PII keyring |
| `cases.py` | alerts list/get/dismiss, cases CRUD/assign/notes/close, mule profile, accounts, dashboard summary | ALERTS_READ, CASES_* | the dashboard runs raw counts in `tenant_tx`, gated per permission |
| `investigator.py` | evidence bundle, drafts generate/create/approve/reject, STR create/approve/export, NCRP create/export, audit list/verify | INVESTIGATOR_*, REPORTS_*, AUDIT_READ | STR maker-checker is enforced in `domain.investigator.validate_str_approval` |
| `trace.py` | complaints (202 + trace job), traces, recommendations accept/reject, account neighbourhood graph | COMPLAINTS_WRITE, TRACES_*, GRAPH_READ | |
| `consortium.py` | share signal, batch lookup, clusters list/detail | CONSORTIUM_SHARE/LOOKUP/OPERATE | clusters are platform-wide, not tenant-scoped |
| `evidence.py` | upload (bounded 64 KiB chunked read), list, download (nosniff, no-store), admin scan result | CASES_WRITE/READ, ADMIN_USERS + `authorize("evidence.scan")` | the scanner fails closed (`allow_signature_only_when_no_clam=False`) |
| `ingest.py` | PUT customer/account, POST vpa, liquidity event, transaction, transaction batch (≤1000) | INGEST_WRITE | idempotent through upsert and `txn_ref` dedupe, not `run_idempotent` |
| `admin_*.py` | auth/me/tenants/api-clients/memberships/logout/revoke-sessions; models register/promote; policies CRUD/shadow/approve/activate; risk feeds | ADMIN_* plus `authorize()` for 6 actions | |
| `internal_jobs.py` | `POST /internal/jobs/tick` | HMAC over the timestamp (±300s), checked against the decoded or raw `TICK_SECRET`, plus a nonce | runs one worker tick inline in the HTTP request |
| `dev_scenarios.py` | `POST /v1/dev/scenarios/{name}:run` | DEV_SCENARIOS | mounted only when ENV is dev or demo |

### 7.3 Findings (API)
- **BUG (idempotency poisoning):** if the handler raises, the key stays `IN_PROGRESS` forever. Every retry with the same key then gets a conflict, and nothing releases or expires the key. The handler and `complete()` also run in separate transactions, so a crash between them leaves the side effect committed with no stored response. The TTL is 24h while the retention config says 7d.
- **BUG (model registry):** `CreateModelRequest.status` accepts `CHAMPION` at registration. That bypasses the promote path (sha256 requirement, retiring the previous champion), so two CHAMPIONs of one kind can exist.
- **BUG (case assign):** `cases:assign` never checks `assignee_user_id` against `memberships` for the tenant. Any UUID is accepted, including a user from another tenant or a non-existent one.
- **Security:** `_check_allowed_ip` uses `request.client.host` (the proxy peer) instead of the XFF-resolved `request.state.client_ip`. Behind Render or HF the API-key IP allowlist checks the proxy's IP.
- **Security:** JWKS has no stale-on-error. Once the cache goes stale, a failed JWKS fetch fails every human authentication.
- **Design risk:** trusted confirmation is authenticated only by the confirmer's mobile number in the body.
- Policy lifecycle: a RETIRED policy can be re-activated without re-approval. Shadow mode needs only ADMIN_POLICIES. `actor_uuid` falls back to `tenant_id` for API clients that have no user.
- `PaymentOutcomeRequest.occurred_at` and `rrn` are accepted but ignored (`extra=forbid` makes clients send them, yet they have no effect).
- The authz fail-open formerly noted in §4 is fixed (unknown actions are denied); every action passed to `authorize()` is mapped in `_ACTION_REQUIRED_PERMISSION`.
- Dashboard: `active_traces` also counts `DONE` traces. `mode="simulated"` is hard-coded even on the Postgres path (R1 wording). The in-memory branch reads private repo attributes (`_records`, `decisions`) from the API layer (R17 leak). `quarantined_evidence` is gated by CASES_READ.
- R14 gaps:
  - Path parameters `customer_ref`, `external_ref` and `account_ref` have no length limit.
  - List items have no per-item length limit: `reason_codes`, `linked_txn_refs`, `document_refs`, `txn_rrns`, `evidence_ids`.
  - `CreateComplaintRequest.reported_at` accepts naive datetimes (R6).
  - `allowed_ips` items are free strings, so an invalid CIDR gives a DB error and a 500 instead of a 422.
  - `ConsortiumLinkIn.weight` has no upper bound.
  - `balance_paise` and `balance_after_paise` are unbounded.
- `/internal/jobs/tick` runs a full tick (reclaim, outbox, sweep, jobs) inside the HTTP request, so a large backlog can exceed the pg_net or GitHub Actions timeout. When the API serves ticks, the worker runtime falls back to the API-engine repos (`cases_repo`, `holds_repo`, …) for overrides.
- `/audit:verify` walks the whole tenant chain synchronously in the request (R18 at scale).
- `approve_str_report` updates without a status or version predicate in the WHERE clause. Two concurrent approvals by different checkers both succeed (last write wins on `approved_by`).
- `RiskFeedService` is built without `key_provider`, which confirms the KeyProvider bypass from §6.

## 8. Workers and CLI

### 8.1 `workers/`
- `bootstrap.py`:
  - `build_feature_store` maps `FEATURE_STORE_IMPL` to memory, postgres, redis, or resilient (Redis primary with Postgres fallback, with a timeout).
  - `build_worker_runtime` wires the Postgres repos on the worker engine (`WORKER_DATABASE_URL`, role `prahari-worker`), takes optional overrides, and registers the due-holds sweeper (`limit = max(WORKER_BATCH_SIZE, 50)`).
  - `run_standalone_worker` handles SIGINT/SIGTERM. On Windows `add_signal_handler` is suppressed and KeyboardInterrupt is caught in `runner.main`.
- `runtime.py`, `tick_once` order:
  1. reclaim expired leases
  2. relay outbox (200 rows, fan-out through `TOPIC_SUBSCRIBERS`)
  3. `sweep_due_payments`
  4. registered sweepers
  5. claim jobs (60s lease)
  6. run the claimed jobs **sequentially**
  7. mark succeeded, or failed with backoff `min(900, 5·2^attempts)·U(0.5,1.5)`, or DEAD once `attempts >= max_attempts`
  8. update the queue-depth gauge

  `run_forever` loops at once while there is work, otherwise waits `poll_interval`.
- `handlers/builtin.py`: the topic→job map follows S9.15. Real handlers:
  - `mule.features.update` runs `MuleMonitorService.evaluate_account`.
  - `notice.deliver` runs `mark_notice_delivered`, which sets delivery status `SIMULATED`.
  - `str.check_due`, `trace.run` (`execute_trace`), and `consortium.aggregate` (a full `recompute_clusters`).
  - `webhook.deliver` signs through `WebhookSender`.
  - Everything else only logs: `*.audit.sync`, `payment.*.audit`, `payment.released/declined.notify`, `mule.alert.evaluate`, `alert.case.link`.
- `runner.py`: `python -m prahari.workers.runner`.

### 8.2 `cli/app.py` (Typer)
- `api-client create`: prints the key and secret once. `created_by` is the tenant_id, not a user.
- `seed-bank`: goes through `IngestService`.
- `worker tick|run`.
- `verify-audit [--tenant]`: verifies the platform chain when no tenant is given.
- `scenario run`.
- `replay`.
- `partitions ensure`: calls `prahari.ensure_monthly_partitions`.
- `archive`: dry-run only.
- `rotate-keys [--tenant UUID] [--dry-run]`: re-wraps PII to the active kid on the worker engine.

### 8.3 Findings (workers and CLI)
- **BUG (webhooks never delivered in production):**
  - No code or schema provides a tenant webhook URL or secret. There is no webhook table, `WorkerDeps.webhook_secrets` is never wired in `bootstrap`, and no outbox producer puts `target_url` or `secret_hex` in a payload.
  - So every `webhook.deliver` job falls through to `_log_only` and is marked SUCCEEDED, even though the docs describe signed webhooks. Only the tests exercise the delivery path.
- **Security (webhook handler):**
  - If `target_url` is present but `secret_hex` is missing, the handler signs with a hard-coded `b"k"*32` secret.
  - `tenant_code` defaults to `"PRBA"`.
  - `data` defaults to the **whole job payload**, which would include `secret_hex` in the body sent to the receiver.
  - The design itself puts webhook secrets in plaintext in `jobs.payload`.
- **R2 / no-op handlers:** `payment.released.notify` and `payment.declined.notify` only log, so customers are never notified of payment release or decline. `mule.alert.evaluate`, `alert.case.link` and all `*.audit.sync` handlers are also no-ops, yet they are reported as SUCCEEDED.
- **Lease overrun leads to double execution:**
  - A batch of up to `WORKER_BATCH_SIZE` jobs is claimed with one 60s lease and run one after another. Slow jobs (`trace.run`, `consortium.aggregate`) can push later jobs past their lease.
  - `reclaim_expired_leases` on another worker or tick then re-queues them. Because `mark_job_*` doesn't check `locked_by` (§6), both executions "complete".
  - API ticks all use the default `worker_id="worker-1"`.
- **Head-of-line blocking:** an exception in reclaim, relay, `sweep_due_payments` or any sweeper aborts the tick before jobs are claimed. In `run_forever` that is logged and retried forever, so a single poison hold or payment stops all job processing. Through `/internal/jobs/tick` it returns a 500.
- `consortium.aggregate` recomputes **all** clusters for every signal, so N signals in a burst cause N full recomputes (no coalescing).
- `mark_notice_delivered` has no `sent_at IS NULL` guard. A retried job moves `sent_at`/`notified_at` later, which can turn an on-time notice into a late one in the SLA records.
- `FEATURE_STORE_IMPL=redis` with no Redis client silently falls back to `InMemoryFeatureStore` (per-process, lost on restart).
- The CLI `worker run|tick` always uses `PostgresFeatureStore`, ignoring `FEATURE_STORE_IMPL` and Redis, while `python -m prahari.workers.runner` honours it. Features updated by the CLI worker never reach Redis, which adds to the §6 Redis staleness issue.
- **R1 (fabricated output):** `prahari replay` does no work. It loops `events` times, sleeps, and prints `replayed_events=N`; no events are generated, sent or validated, despite its docstring.

## 9. Backend config and tests

### 9.1 `backend/config/`
- `sop/rbi_draft_2026_09_11.yaml` (DRAFT, implement by 2027-04-01):
  - Minimum amount ₹1,000 (100000 paise).
  - Excludes NODAL, POOL, ESCROW and SPECIAL_PURPOSE accounts. Counts calendar days in IST.
  - Notice SLA: 5 minutes for digital, end of next day for non-digital.
  - Windows: explanation 20d; decision 10d after an explanation or 30d without one; continuation wait 30d; auto-release on day 31; maximum 60d.
  - Late explanations are accepted as information. A missed decision is recorded as a breach and escalated.
  - Account-level holds need a second approval by COMPLIANCE_OFFICER and at least 80 characters of justification.
  - Retention: the later of 5 years from the hold and 10 years from account closure. Grievance window 30d. STR check after 7d (a demo control).
  - `SopConfig` validates each field's range but nothing across fields (for example `auto_release_on_day` ≤ `max_hold_days`, or `decision_without_explanation_days` < `auto_release_on_day`).
- `policy/default_v1.yaml` (2026.12.0). Rules R001 to R006:
  - R001: kill switch → DECLINE.
  - R002: payee is a consortium-confirmed mule or has a revoked mobile → review. Both cases use reason `PAYEE_CONSORTIUM_CONFIRMED`, which is wrong for a revoked mobile.
  - R003: payer ≥ 0.90 and payee ≥ 0.85 → review.
  - R004: payer aged 70+ or PwD, amount > ₹50k, APP transfer, payee not whitelisted → TRUSTED_CONFIRM.
  - R005: amount ≥ ₹10k, APP transfer, individual-type payee, not whitelisted → DELAY 3600s.
  - R006: WARN on payer ≥ 0.55 or payee ≥ 0.60.
  - Degraded mode allows payments below ₹10k and sends the rest to review.
- `models/baseline_{payer,mule}_v1.yaml`: hand-set logistic priors (intercepts −3.2 and −3.5), each with a note that they are not learned.
- `notices/`: 13 templates × en/hi/bn, IN_APP only, each with front matter (`version`, `review_status`). Variables match across languages. **All 26 hi/bn templates are `NEEDS_NATIVE_REVIEW`**, and the renderer ignores `review_status` (§6), so unreviewed translations reach customers. There are no templates for payment release or decline, which matches the no-op `payment.*.notify` handlers in §8.

### 9.2 `backend/tests/` (≈19.3k lines; 201 test functions plus parametrised cases and Hypothesis state machines, giving 277 collected in the default run)
- Layout: `unit/`, `property/`, `api/`, `security/`, `integration/`, `e2e/`, `perf/`, and `factories/` (in-memory fakes for each port plus `db_rows.py` row builders).
- The default `addopts` excludes `integration`, `redis`, `clamav`, `e2e` and `perf`. `poe test-int` overrides it with `-m "integration or api"`.
- `conftest.make_test_settings()` builds deterministic test keys (fill bytes 1–8). `integration/conftest.db_as(role, tenant, scope)` opens a rollback-only connection using `SET LOCAL ROLE` and the `app.*` GUCs.
- **How the Postgres repos are covered:** many `api/` tests (`test_holds`, `test_trace`, `test_investigator`, `test_consortium`) drive the real `Postgres*Repository` classes against a **scripted fake engine** (`_eng([_Res([...]), ...])`) that returns canned rows in call order. These tests make up most of the 85% coverage gate, but they pin the SQL call *sequence*, not SQL *semantics*. They cannot catch issues such as duplicate breaches, missing `locked_by` checks, or a WHERE without a status guard, and any refactor that changes query order breaks them.
- **Real-DB integration tests are thin:** about one scenario per repository. Repo-level tests (`test_holds_db`, `test_cases_db`, `test_trace_db`, `test_payments_db`, `test_investigator_db`, `test_consortium_db`, `test_key_rotation_db`) connect with `TEST_DATABASE_URL`, which defaults to the **`postgres` superuser, which bypasses RLS**. Their "cross-tenant" assertions therefore test the application's `WHERE tenant_id = …` filters, not RLS. RLS itself is tested properly only in `test_schema_and_rls`, `test_m2_db_boundaries`, `test_auth_db` and `test_uow_and_health`, through `db_as` and `SET LOCAL ROLE`.
- Several integration tests call `pytest.skip` when `TEST_DATABASE_URL`, `WORKER_DATABASE_URL` or `REDIS_URL` is unset, while others fall back to the local default DSN. That inconsistency means a CI run without the env vars silently skips them. The integration tests also insert tenant rows with random codes and never clean them up.
- Bugs in §6–§8 that no test exercises:
  - idempotency key left IN_PROGRESS after a handler exception (only a *seeded* IN_PROGRESS row is tested)
  - CHAMPION status at model registration
  - case assignee membership
  - LEA hold expiry
  - duplicate NOTICE_LATE breaches across ticks
  - `prahari replay` (the CLI test is only `--help`)
  - webhook delivery without a test-only `webhook_secrets`
  - the API-key IP allowlist behind a trusted proxy
- Inspection depth: I read the conftests, the CLI smoke test and the holds/workers integration tests in full. For the rest of the suite I checked inventory, markers and DB roles, and grepped for each finding above. Individual assertions in the large API and factory files were not reviewed line by line.

## 10. `ai/` (Layer 2: `prahari-ai`, depends on the `prahari` backend package)

### 10.1 Layout (138 tracked `.py` files, about 15.8k lines)
- `simulation/scamworld/`: synthetic personas, normal behaviour, scam scenarios, mule networks, graph generator and label simulator.
- `data_ingestion/`: PaySim and AMLworld loaders, dataset validation and manifests.
- `features/`:
  - `registry.py` (986 lines) is the feature catalogue: source, calculation, window, missing-value policy, leakage-risk tag (`point_in_time`, …) and monotonicity for each feature.
  - `payer/builder.py` builds the offline (training) and online (serving, from fs-1) payer features.
  - `mule/`, and `graph/` (graph builder, node/edge features, graph stats; graphs saved with `torch.save` as `.pt`).
- `models/`: payer LightGBM with monotonic constraints and ONNX export; mule XGBoost tabular plus hybrid with graph embeddings; graph GraphSAGE/GAT trainer and embeddings. Models are persisted as JSON, not pickle.
- `calibration/` (versioned JSON calibrators), `evaluation/`, `explainability/` (payer SHAP, mule/graph explanations, reason mapper), `monitoring/` (data drift, concept drift, prediction monitor, Evidently reports).
- `fusion/risk_fusion.py`: `RiskFusionService` uses a calibrated weighted 0.55/0.45 blend, max-risk, or noisy-or. A confirmed-mule or revoked-mobile signal is never diluted below the beneficiary score. Missing signals are listed and add `PARTIAL_SIGNAL_FUSION`; a missing beneficiary is never treated as zero risk.
- `inference/`:
  - `loader.py` verifies checksums, warms up ONNX (CPU, 1 thread) and checks schema and calibrator versions.
  - `registry.py` is a file-backed `LocalModelRegistry` with promotion gates (leakage checks, metrics, calibration, model card, approver), retire-on-deploy, rollback, and a JSONL audit.
  - `provider.py` holds `LocalPayerRiskProvider`, `SnapshotBeneficiaryRiskProvider`, and `Part1PayerModelAdapter` (the bridge to the backend's `PayerRiskModel`).
  - `fallback.py` falls back to the backend YAML baseline with status `FALLBACK_USED`.
- `rag/`: ingestion of the policy corpus (SOP YAML plus curated references with authority/DRAFT tags), chunking, in-memory hybrid retrieval, reranking, citations, evaluation.
- `investigator/`:
  - A linear LangGraph `StateGraph`: scope/injection guard → gather evidence → graph/trace → policy RAG → conflicts and gaps → synthesize → validate.
  - Read-only tool allowlist with a step budget.
  - `DeterministicGroundedLLMProvider` (en/hi/bn), plus an optional `OpenAICompatibleLLMProvider` (vLLM/Ollama) layered on top of the deterministic draft.
  - The post-generation validator checks EV-ID grounding, policy-chunk grounding, that DRAFT warnings are kept, INR amount parity, and banned overclaim phrases. On any error it fails closed.
- `artifacts/`: only the 3 manifests and the reports are tracked. `models/` and the other artifact folders are gitignored.
- `tests/`: unit, leakage, graph, inference, rag, investigator, security, integration, evaluation.
- Unsafe-deserialization scan over tracked sources: no `pickle`, `joblib`, `torch.load`, `eval`, `exec`, `subprocess` or `yaml.load`.

### 10.2 How the backend uses it
- `adapters/models/ai_bridge.py` imports `ai.inference.provider` lazily when the payer model is configured as ONNX.
- `application/investigator/generator.py` imports `ai.investigator` lazily, after inserting the repo root into `sys.path`.
- **The backend Docker image contains neither `ai/` nor its dependencies** (it copies only `backend/src` and `backend/config`). In the container both paths therefore always use their fallbacks: the payer model is the YAML baseline, and drafts come from `_deterministic_bundle_draft`. The ML and LangGraph paths run only in a local dev checkout that has `ai/` and its venv.

### 10.3 Findings (ai)
- **BUG (portability):** the tracked manifests store **absolute Windows paths** (`D:\work\prahari-Guard\ai\artifacts\models\…`). `_resolve_portable_artifact` falls back to `Path(p).name`, but on Linux/POSIX `PurePosixPath(r"D:\…\payer-lgbm-v1.onnx").name` is the **whole string**. The fallback therefore never resolves on CI or Linux. The model binaries are also gitignored, so a fresh clone has manifests that point at missing files. The manifests also expose the local directory layout.
- **Train/serve skew in payer features:**
  - Training (`build_offline_payer_feature_dataset`) uses real `prev_txn_ts`, `prior_30d_amounts`, declared monthly credit, and so on.
  - Serving (`compute_online_payer_features_from_fs1` via `Part1PayerModelAdapter`) always passes `prev_txn_ts=None`, `declared_monthly_credit_paise=None`, `prior_30d_amounts_paise=()`, `trusted_contact_active=False`, and the wall clock as `event_ts`.
  - The offline builder hard-codes `failed_count_24h=0`.
- **Hot-path I/O in fallback:** every fallback call to `evaluate_payer_fallback` re-reads and parses `REPO_ROOT/backend/config/models/baseline_payer_v1.yaml`. This bypasses `PRAHARI_CONFIG_DIR` (the a001409 config-root fix), and the path does not exist outside a repo checkout.
- **Post-hoc timeout:** `LocalPayerRiskProvider` measures latency *after* inference finishes. A slow inference is completed, thrown away, and followed by a fallback computation, so the latency budget is never actually enforced (the R18 synchronous-inference note from §6 also applies).
- The fallback status is dropped: `Part1PayerModelAdapter` maps a `FALLBACK_USED` assessment into a plain `ModelScoreResult`. The only trace is the `model_label` string; there is no degraded flag in the decision.
- `LocalPayerRiskProvider.__init__` swallows every load error, including `PermissionError` from `require_approved` and checksum mismatches. The backend bridge logs a warning and continues on the baseline, so a tampered or unapproved model in prod gives a warning, not a startup failure.
- `load_mule_artifact` skips the schema-compatibility and calibrator/model-version checks that `load_payer_artifact` performs.
- `LocalModelRegistry`:
  - `promote` doesn't check the current state, so a REJECTED model can be promoted.
  - The approver may be the trainer (no separation of duties).
  - Manifest writes are not atomic.
  - Rollback re-deploys a RETIRED version without re-running the gates.
  - All three tracked manifests are `CALIBRATED`, not `APPROVED`, so with `require_approved=True` in prod they would be rejected.
- Investigator:
  - Every `generate_draft` request builds a new `InvestigatorToolRegistry`, which **re-reads and re-indexes the whole RAG corpus** synchronously on the event loop.
  - The tool budget silently skips later tools (`{}`), and the result is reported as evidence gaps (for example `MISSING_FUND_TRACE`) rather than as budget exhaustion.
  - With `OpenAICompatibleLLMProvider`, the LLM's prose replaces the grounded markdown. Evidence summaries (which can include customer free text and notes) go to the external endpoint unredacted (R13). Only the operator question is wrapped as untrusted, and the 3500-character truncation can cut citations.
  - The amount check only recognises the `INR 1,234.00` format: `₹`, `Rs`, lakh grouping and Devanagari numerals all pass unchecked. The executive summary always contains the amounts, so a narrative that drops them still passes. When the evidence has no amounts, any invented figure passes.
- `datetime.now(UTC)` appears in 16 `ai/` modules. R6 covers the backend, but it makes registry, drift and report outputs non-reproducible.
- `ai/artifacts/reports/evidently_amount_smurfing.html` is an untracked generated report in the working tree.

## 11. `web/` (Layer 3: Next.js 16, React, TanStack Query, zod, Supabase SSR)

### 11.1 Layout
- `src/app/(public)/`: landing, `signin` (Supabase email/password, or paste an operator JWT), `signup`, `mfa`.
- `src/app/(protected)/dashboard/`:
  - home (KPIs and charts), `alerts[/id]`, `accounts[/id]`, `payments[/id]`, `holds[/id]`
  - `investigations[/caseId]` (evidence upload, list, download and scan review; the AI `InvestigatorPanel`)
  - `fund-tracing[/traceId]`, `graph[/accountId]` (Cytoscape `GraphExplorerWorkspace`), `consortium[/networks]`
  - `reports[/id]`, `models[/id]`, `notifications`, `settings`
  - `admin/{users,policies,audit,institutions}`
- BFF route handlers:
  - `api/auth/session`:
    - GET returns `me` from the cookie token.
    - POST verifies a token against `/v1/me`, then sets the httpOnly `prahari_access_token` and `prahari_tenant_code` cookies (8h, SameSite=Lax).
    - PATCH switches tenant. DELETE calls `/v1/auth/logout` and clears the cookies.
  - `api/proxy/[...path]`:
    - Allows only `/v1/*` plus `GET /health/ready`, rejects traversal segments, and checks same-origin CSRF on non-GET requests.
    - Forwards Bearer, `X-Prahari-Tenant`, Accept, Content-Type, Idempotency-Key and X-Request-Id, with a 20s timeout and `redirect: manual`.
  - `api/ai-artifacts`: reads fixed JSON files under `../ai/artifacts` for authenticated sessions.
- `src/proxy.ts` (the Next 16 name for middleware): refreshes the Supabase SSR session and redirects `/dashboard/*` to `/signin` when there is neither a Supabase user nor the httpOnly cookie. `dashboard/layout.tsx` repeats the check on the client and builds the sidebar from `me.permissions`.
- `lib/`:
  - `api/client.ts` (`PrahariApiClient`): zod response validation; retries GETs on 502/503/504; generates an Idempotency-Key for each POST/PUT; maps 401 to `onUnauthorized`; parses problem+json.
  - `permissions/rbac.ts`, `formatters` (money/dates/identifiers), `constants` (reasons/risk/status/features), `query/` keys.
  - `types/api/openapi.d.ts` (7070 lines, generated) and the hand-written `contracts.ts` zod schemas.
- `next.config.ts`: CSP (`script-src 'self' 'unsafe-inline'`, plus `'unsafe-eval'` in dev; `connect-src` is self + API origin + Supabase origin), X-Frame-Options DENY, nosniff, Referrer-Policy and Permissions-Policy. Optional standalone output.
- Tests:
  - Vitest: `tests/*.test.ts(x)` covering components, the API client, contracts and security.
  - Playwright (`e2e/journeys.spec.ts`): journeys A–G plus responsive/axe checks. It runs against `e2e/support/run_e2e_backend.py`, which is the real FastAPI app wired to the **in-memory fakes from `backend/tests/factories`** with an HS256 test secret, on port 8010. The web app runs on 3010.
- XSS scan: no `dangerouslySetInnerHTML`, `innerHTML`, `eval` or `new Function`. AI draft markdown is rendered as text.

### 11.2 Findings (web)
- **Two auth modes, and the hardened one is not the default:**
  - With Supabase configured, password sign-in never calls `establishCookieSession`. The Supabase session lives in JS-readable `@supabase/ssr` cookies, and `PrahariApiClient` calls the backend **directly** from the browser with `Authorization: Bearer` (hence `connect-src` includes the API origin).
  - The httpOnly-cookie BFF is used only for the "paste operator JWT" flow.
  - The sign-in page text ("HttpOnly cookie (never localStorage)") therefore over-states the protection of the main flow, and `'unsafe-inline'` scripts weaken the CSP that would limit token theft.
- The password sign-in form's `tenantCode` field is collected and validated but never used.
- **Expired-token stickiness:** the BFF cookie is set for 8h whatever the JWT's `exp` (Supabase defaults to 1h), and there is no refresh path for the cookie mode. After expiry every proxied call returns 401 until the user signs in again.
- CSRF and cookie flags:
  - `verifySameOriginCsrf` compares Origin/Referer with **`x-forwarded-host` when present**, and that header comes from the request (spoofable by non-browser clients).
  - With neither Origin nor Referer, `X-Prahari-CSRF: 1` is accepted. Low risk for browsers, because cross-site requests carry Origin and custom headers need a preflight.
  - `secure` cookies depend on `NODE_ENV=production` plus an `https:` URL or `x-forwarded-proto`. Behind a proxy that doesn't send XFP, the cookies are not Secure.
- `PrahariApiClient` creates a **new Idempotency-Key for every POST/PUT**, so a double-click or a manual resubmit gets a fresh key. Backend idempotency then protects only against network retries (and the client never retries POST).
- `/api/ai-artifacts` is open to any authenticated user with no permission check (R15). It reads `process.cwd()/../ai/artifacts`, which is absent in the web container, and returns the manifests including their absolute local paths (§10.3).
- The proxy exports only GET/POST/PUT/DELETE. That is fine today because the backend has no PATCH or HEAD-specific routes, although `HEAD /health/ready` is allowlisted and the HEAD handler is never exported.
- The E2E suite never touches Postgres, RLS, Redis or workers, because the e2e backend runs on the in-memory fakes. Green Playwright runs validate the UI and API contracts, not persistence.
- `auth-context.hydrate` depends on `tenantCode`, and the effect depends on `hydrate`. The first `setTenantCode` therefore re-runs hydrate (a second `/v1/me` call and a second auth-state subscription) before settling.

## 12. Prioritised findings (summary across §1–§11)

Severity reflects impact on a regulated payments deployment. "Confirmed" means verified by reading the code paths (and greps) in this pass. None has been reproduced at runtime yet.

### P0: correctness or compliance at risk
1. ~~**Live scoring silently loses risk signals** (§6).~~ **FIXED** (reference-signal overlay; see §6). The Redis `set_*_cache` methods are never called in production, so under the default `resilient` store, scoring misses consortium, mobile-risk, mule, liquidity, whitelist and payee-account signals while reporting `degraded=False`. The CLI worker also writes only to Postgres (§8).
2. ~~**`payee_edges` is never written** (except by whitelist)~~ **FIXED** (upsert on EXECUTED; see §6), so on the Postgres path every payee looks first-time (§6).
3. **LEA-directed holds never expire** because `lea_valid_until` is hard-coded to `None` (§6). **FIXED**: `lea_valid_until` is stored and LEA holds are released when it passes (integration-tested).
4. **Duplicate SOP breaches**: NOTICE_LATE and DECISION_LATE are recorded again on every tick, which distorts the MIS and breach reports (§6). **FIXED**: each breach kind is recorded once per hold; the next deadline moves on.
5. **UNDER_REVIEW payment deadlines are never swept** (§6). **FIXED**: the payment sweep includes `UNDER_REVIEW` and expires it at the review SLA.
6. **Webhooks are never delivered.** There is no configuration source, yet the jobs are marked SUCCEEDED. Payment release/decline notifications and several audit-sync handlers are no-ops too (§8, R2). **FIXED**: `WEBHOOK_ENDPOINTS_JSON` config; payload can no longer choose URL or secret; no-op subscriptions removed.
7. **Idempotency keys stay IN_PROGRESS forever** after a handler exception, blocking legitimate retries (§7). **FIXED**: a raising handler releases its key; stale `IN_PROGRESS` keys expire after a lease.
8. **A model can be registered directly as CHAMPION**, bypassing the promotion checks and allowing two champions (§7). **FIXED**: registration cannot set `CHAMPION`; promotion is the only path.
9. **Job double-execution**: one lease covers a whole sequential batch, `reclaim` ignores `max_attempts`, `mark_*` doesn't check `locked_by`, and `execute_trace` is not idempotent (§6, §8). **FIXED**: per-job leases, `reclaim` honours `max_attempts`, `mark_*` checks `locked_by`, idempotent trace execution.

### P1: security and privacy
10. The API-key IP allowlist checks the proxy peer, not the client IP (§7). **FIXED**: allowlist and pre-auth rate limit use the proxy-resolved client IP.
11. Supabase-mode web sessions keep the bearer token in JS-readable storage while the CSP allows `'unsafe-inline'` scripts. The httpOnly BFF covers only the JWT-paste flow (§11). **PARTIAL**: per-request nonce CSP without `'unsafe-inline'` scripts. Open: move Supabase-mode sessions to httpOnly cookies.
12. The webhook handler can sign with a hard-coded `b"k"*32` secret and can echo `secret_hex` in the payload (§8). Decrypt falls back to no AAD (§6). `RiskFeedService` bypasses the KeyProvider (§6, §7). **FIXED**: no default secret, no `secret_hex` echo, AAD required on decrypt, `RiskFeedService` uses the KeyProvider.
13. Case assignment accepts any UUID, including users from other tenants (§7). **FIXED**: assignee must hold an active membership in the actor's tenant (else 404).
14. The optional external LLM receives unredacted evidence (notes and customer text) (§10, R13). **FIXED**: outbound prompt is PII-redacted and truncated on a line boundary.
15. Unreviewed hi/bn notice translations reach customers because `review_status` is ignored (§6, §9). **FIXED**: non-`en` templates reach customers only when `APPROVED`, else `en` is used.
16. JWKS has no stale-on-error fallback, so an IdP blip means total human-auth outage (§7). **FIXED**: stale-on-error JWKS cache (≤ 6 h) with retry back-off; cold start without keys is a 503.

### P2: reliability and operations
17. One failing sweeper or hold aborts the whole tick and starves job processing. Tenants can be starved by the sweeper ordering (§6, §8). **FIXED**: per-row savepoints and per-tenant isolation in both sweepers; fair per-tenant share for holds.
18. `/internal/jobs/tick` and `/audit:verify` do unbounded work inside the HTTP request (§7). **FIXED**: windowed `audit:verify` (`from_seq`, `limit`, `next_from_seq`) off the event loop; sweeps bounded per tenant.
19. Nothing purges idempotency keys, nonces, outbox rows or jobs; retention is dry-run only (§5, §6). **FIXED**: throttled worker purge of jobs, published outbox, nonces, revoked tokens and idempotency keys.
20. `consortium.aggregate` recomputes all clusters for every signal, and there is no per-bank dedupe (§6, §8). **FIXED**: latest signal per bank; aggregate jobs coalesce.
21. The investigator rebuilds the RAG index on every draft request, and AI fallback re-reads YAML on every call, both synchronously (§10). **FIXED**: cached RAG store and baseline model; registry built off the event loop.
22. `notice.deliver` retries can move `sent_at` later and turn an on-time notice into a breach (§8). **FIXED**: `sent_at` keeps the first successful delivery time.

### P3: AI/ML validity
23. Payer features skew between training and serving (§10). **FIXED in code**: training uses `serving_parity` (serving feature path, equality-tested). Open: retrain `payer-lgbm-v1` as a new version.
24. Model manifests hold absolute Windows paths and the binaries are gitignored, so they are not portable (§10). **FIXED**: manifests store `ai/`-relative paths; Windows paths resolve on Linux. Binaries stay untracked by design (mount them).
25. The `ai/` package isn't in the backend image, so ONNX and LangGraph never run in the container (§10). **FIXED**: opt-in `docker/backend-ai.Dockerfile` (CI-built and smoke-tested); prod with `onnx` fails startup instead of silently falling back.
26. The model registry gates are bypassable: promote from any state, rollback without re-gating, no separation of duties (§10). **FIXED**: forward-only states, separation of duties, approval preserved, rollback re-gated, atomic writes.

### P4: truthfulness and test validity
27. `prahari replay` prints fabricated results (R1) (§8). The dashboard hard-codes `mode="simulated"` (§7). `simulate_policy` uses hard-coded facts (§5). **FIXED**: replay prints measured outcomes and exits 1 on failure; dashboard `mode` is real; simulation replays stored facts.
28. Repository integration tests run as the `postgres` superuser, so they don't test RLS. Fake-engine API tests pin the call order, not SQL semantics. E2E runs on in-memory fakes (§9, §11). **PARTIAL**: holds, investigator and dashboard repository tests now run as `prahari_api`/`prahari_worker`, guarded by a no-superuser/no-BYPASSRLS test. Open: other fake-engine API tests and the in-memory E2E.
29. R14 and R17 gaps: unbounded path parameters and list items, naive `reported_at`, invalid CIDR giving a 500; `application/ingest` imports `api.schemas`; the dashboard reads private repo attributes (§5, §7). **FIXED**: bounded path params and list items, aware datetimes, CIDR 422, ingest DTOs in `application/`, dashboard behind a `DashboardRepository` port.
30. R20 gaps: no audit entry for policy/model lifecycle, auto-opened cases or case notes (§6). **FIXED**: policy/model lifecycle, auto-opened cases and case notes are audited.

### Suggested order of work
P0 items 1–5 (scoring signal integrity and SOP deadline correctness) → 7–9 (idempotency and queue safety) → 6 (decide on webhooks: implement them or remove the claim) → P1 → the rest. Items 1, 2, 4, 7, 8 and 13 each have a small, testable fix.

**Follow-up fixed (2026-12-12):** analyst case-note bodies are now encrypted at rest (R13): migration `20261212130000`, `case_note_crypto` helper, `prahari encrypt-case-notes` backfill, and `case_notes.body_enc` covered by key rotation.
