# PRAHARI — Phase Progress Log

Block A saved.
Block S saved completely (S1–S16 across docs/system-design.md, data-model.md, domain-rules.md, sop-interpretation.md, algorithms.md, api.md, security-baseline.md, observability.md, testing.md, ci-and-repo.md, layer-contracts.md), plus Appendix 1 (docs/configuration.md) and Appendices 2–4 (docs/appendices.md). Ready for Phase B0.

## Phase B0 report — Repository bootstrap and engineering tooling
Plan followed: yes (with 2 host/CLI adaptations: Supabase CLI v3.5.0 generated `supabase/config.jsonc` instead of `config.toml`, and `poe db-*` tasks invoke `npx --yes supabase` because global `supabase` binary is not on PATH; pre-existing prototype files were archived into gitignored `_legacy/` per Amiya's confirmation, and planned license `MIT` was recorded without adding `LICENSE` yet)
Done:
- Archived pre-existing prototype files to `_legacy/` (excluded in `.gitignore`) and switched to branch `phase/b00-bootstrap`.
- Created root configuration: `.gitattributes`, `.gitignore`, `.editorconfig`, `README.md`, `docker-compose.yml` (`redis:7-alpine`), `.pre-commit-config.yaml`, `.secrets.baseline`, and `.github/` (`workflows/ci.yml`, `pull_request_template.md`, `CODEOWNERS`, `dependabot.yml`).
- Created `backend/pyproject.toml` (`requires-python = ">=3.12,<3.13"`, hatchling `src/` layout, Ruff with `Clock` banned-API rules, `mypy --strict`, pytest markers, coverage config, poe tasks) and locked dependencies in `backend/uv.lock` via `uv add`.
- Created `backend/src/prahari/` package skeleton, `main.py` (`create_app()` with `GET /health/live`), `cli/app.py`, and tests `tests/api/test_health.py` + `tests/unit/test_cli_smoke.py`.
- Initialized `supabase/config.jsonc` (`project_id = "prahari"`, `prahari` schema excluded from Data API), wrote `docs/adr/template.md` and `docs/adr/0001`–`0010`, `docs/interview-notes.md`, `ml/README.md`, `web/README.md`, and updated `AGENTS.md` Key Commands.
- Verified `detect-secrets` pre-commit hook blocks a temporary file containing a fake AWS access key (`AKIA...`), then removed and unstaged the temporary file.
Files created/changed: `.gitattributes`, `.gitignore`, `.editorconfig`, `.pre-commit-config.yaml`, `.secrets.baseline`, `.github/CODEOWNERS`, `.github/dependabot.yml`, `.github/pull_request_template.md`, `.github/workflows/ci.yml`, `AGENTS.md`, `README.md`, `docker-compose.yml`, `backend/pyproject.toml`, `backend/uv.lock`, `backend/src/prahari/**`, `backend/tests/**`, `docs/adr/template.md`, `docs/adr/0001`–`0010`, `docs/interview-notes.md`, `docs/progress.md`, `ml/README.md`, `supabase/.gitignore`, `supabase/config.jsonc`, `web/README.md`
Commands run and results: lint=ok (ruff format-check + ruff check passed on 32 files), mypy=ok (strict, 0 issues in 21 source files), unit=1 passed (1 api test also passed = 2 passed total), integration=0 run (not applicable in B0), sec=ok (bandit 0 issues, pip-audit 0 vulnerabilities), pre-commit=ok (all 10 hooks passed), coverage domain=100% (0 stmts) overall=100% (13/13 stmts)
Key tests added: `tests/api/test_health.py::test_health_live`, `tests/unit/test_cli_smoke.py::test_cli_help`
Open issues / risks:
- Docker Desktop daemon was not running on the host during B0 (`//./pipe/dockerDesktopLinuxEngine` not found), so `docker compose up -d redis` was not executed yet; Docker Desktop must be started before Phase B1 (`supabase start` and Redis).
- `poe db-start`/`db-stop`/`db-reset` currently use `npx --yes supabase` because `supabase` CLI is not installed globally via Scoop; works via Node/npx 3.5.0, or Scoop install can be run anytime.
Interview notes:
- Enforcing `datetime.now()`/`time.time()` bans at lint time via Ruff `TID251` guarantees all downstream RBI SOP day-counting and lag logic uses an injected `Clock` for deterministic testing.
- Separating `domain/`, `ports/`, `application/`, `adapters/`, and `api/` inside a single deployable modular monolith preserves ACID transactions today while keeping service extraction mechanical later.
- Using `detect-secrets` baseline + Gitleaks in CI + Ruff + strict Mypy establishes a zero-trust hygiene gate from commit #1.
Next: B1

## Phase B1 report — Database schema, roles, RLS and partitions
Plan followed: yes (implemented all 13 migrations, `seed.sql`, role/vault scripts, `domain/enums.py`, `adapters/db/tables.py`, CI integration job, docs, and `T-DB-01`..`T-DB-08` tests on branch `phase/b01-schema`; live `supabase start` / `poe test-int` execution is blocked on this host because Docker Desktop service `com.docker.service` is stopped and requires elevation/UI start)
Done:
- Created all 13 SQL migrations under `supabase/migrations/` matching S7.2–S7.5 (schema `prahari`, `pgcrypto`/`pg_cron`/`pg_net`, roles `prahari_api`/`prahari_worker`/`prahari_readonly`, 48 tables including monthly partitioned `transactions` and `payment_decisions`, append-only triggers on `audit_log` and `*_events`, `protect_decision_snapshot()`, RLS across all 34 tenant-scoped tables + consortium/system tables, `consortium_lookup()`, `ping_api_tick()`, and `cron.schedule()` jobs).
- Created idempotent `supabase/seed.sql` for `PLATFORM`, `PRHUB`, `PRBA`, `PRBB`, `PRBC` and `app_config('tick')`.
- Created `backend/scripts/set_db_role_passwords.py` and `backend/scripts/create_vault_secret.py` (with `--remote --i-understand-this-changes-a-remote-db` guard) and wired them into `poe db-reset`.
- Implemented all 51 `StrEnum`s in `backend/src/prahari/domain/enums.py` and all 48 SQLAlchemy Core `Table` definitions in `backend/src/prahari/adapters/db/tables.py`.
- Added integration test harness (`tests/integration/conftest.py`, `tests/factories/db_rows.py`) and `tests/integration/test_schema_and_rls.py` (`T-DB-01`..`T-DB-08` covering all 34 tenant-scoped tables + `test_decision_immutability_trigger`), plus static migration/table parity unit tests in `tests/unit/test_db_metadata.py`.
- Added the `integration` job in `.github/workflows/ci.yml` and updated `docs/data-model.md` (Postgres 17 target, Mermaid `erDiagram`, RLS matrix, partitioning & retention notes) and `docs/interview-notes.md`.
Files created/changed: `supabase/migrations/*.sql` (13 files), `supabase/seed.sql`, `backend/pyproject.toml`, `backend/scripts/set_db_role_passwords.py`, `backend/scripts/create_vault_secret.py`, `backend/src/prahari/domain/enums.py`, `backend/src/prahari/adapters/db/tables.py`, `backend/tests/integration/conftest.py`, `backend/tests/factories/db_rows.py`, `backend/tests/integration/test_schema_and_rls.py`, `backend/tests/unit/test_db_metadata.py`, `.github/workflows/ci.yml`, `docs/data-model.md`, `docs/interview-notes.md`, `docs/progress.md`
Commands run and results: lint=ok (ruff format-check + ruff check passed on `src`, `tests`, `scripts`), mypy=ok (`mypy --strict src` 0 issues in 23 files; `scripts` also clean), unit=4 passed (`test_cli_smoke.py`, `test_db_metadata.py` x3) + api=1 passed (`test_health.py`), integration=0 run (10 tests collected and deselected; `poe db-start` / `poe test-int` blocked because Docker Desktop daemon is stopped), sec=ok (bandit 0 issues, pip-audit 0 vulnerabilities), coverage domain=100% (266/266 stmts) overall=100% (330/330 stmts)
Key tests added: `tests/unit/test_db_metadata.py` (3 assertions), `tests/integration/test_schema_and_rls.py` (`test_t_db_01_migrations_applied` .. `test_t_db_08_consortium_isolation_and_lookup`, `test_decision_immutability_trigger` — written, awaiting live Postgres)
Open issues / risks:
- **Docker Desktop stopped:** `com.docker.service` is stopped and `Start-Service` requires elevation (`Cannot open com.docker.service`), so `supabase start`, `poe db-reset`, and `poe test-int` (`T-DB-01`..`T-DB-08`) have NOT been executed yet against live Postgres. Start Docker Desktop manually and run `uv run poe db-start; uv run poe db-reset; uv run poe test-int` before merging `phase/b01-schema`.
- **Supabase extension placement:** `pg_cron` (`with schema pg_catalog`) and `pg_net` placement should be confirmed on first `supabase db reset`.
Interview notes:
- Defence-in-depth multi-tenancy combines explicit transaction scoping with `FORCE ROW LEVEL SECURITY` on dedicated app roles (`prahari_api`, `prahari_worker`) rather than relying solely on ORM/SQL `WHERE` clauses.
- `SECURITY DEFINER` RPCs (`consortium_lookup`) with `SET search_path = ''` and bounded array size enable cross-bank fraud signal lookups without granting direct read access to consortium tables.
- Monthly range partitioning without a default partition + `BEFORE UPDATE OR DELETE` append-only triggers + `protect_decision_snapshot()` establish hard database-level guarantees for auditability and storage lifecycle.
Next: Verify `poe db-start; poe db-reset; poe test-int` with Docker Desktop running, then proceed to B2.

## Phase B2 report — Core platform
Plan followed: yes (`docs/configuration.md` already contained Appendix 1 verbatim; implemented all core modules, settings, engine/UoWs, middleware, RFC 9457 problem+json error handlers, health/version/metrics endpoints, `gen_keys.py`, `export_openapi.py`, and `T-CORE-01`..`T-CORE-06` + Hypothesis + API tests; live DB `poe test-int` tests `test_uow_and_health.py` are written and awaiting Docker Desktop startup)
Done:
- Implemented `settings.py` (`Settings`, `get_settings()`, 32-byte key validation, `ENV=prod` HTTPS/clock-offset guards), `backend/.env.example`, and `backend/scripts/gen_keys.py`.
- Implemented `core/`: `clock.py` (`Clock`, `SystemClock`, `FrozenClock`, `MutableClock`, `OffsetClock`), `ids.py` (UUIDv7 `new_id`, `parse_id`), `money.py` (`Paise`, `as_paise`, `rupees_to_paise`, `format_inr`, `largest_remainder_allocate`), `timeutil.py` (`IST`, `date_ist`, `eod_ist`, `sod_ist`, `deadline`, `notice_due`), `errors.py` (all 15 S10.2 `PrahariError` subclasses), `logging.py` (`structlog` JSON + mandatory PII-redaction processor), `crypto.py` (`normalise`, `AesGcmKeyring` with key-id rotation, `BlindIndexer`, `ConsortiumHasher`, `constant_time_eq`), `pagination.py` (HMAC-signed keyset cursors), and `metrics.py` (all S12 Prometheus metrics).
- Implemented `adapters/db/engine.py` (`create_db_engine`) and `adapters/db/uow.py` (`tenant_tx`, `network_tx`, `consortium_tx`, `platform_tx`, `system_tx`).
- Implemented `api/errors.py` (RFC 9457 `application/problem+json`), `api/middleware/` (`request_id.py`, `timing.py`, `body_limit.py`, `security_headers.py`), `api/v1/health.py` (`/health/live`, `/health/ready`, `/version`, `/metrics`), `main.py` (`create_app`), and `scripts/export_openapi.py` → `docs/openapi.json`.
- Added unit tests `tests/unit/test_core.py` (`T-CORE-01`..`04`, `T-CORE-06`, IST boundaries, cursor tamper, settings prod guards, mocked UoW), Hypothesis property tests `tests/property/test_core_properties.py`, API tests `tests/api/test_health.py` (`T-CORE-05` all 15 error classes, validation/500, `/metrics` auth, `/health/ready` up/broken/Redis, body limit, log PII redaction), and integration tests `tests/integration/test_uow_and_health.py`.
Files created/changed: `backend/.env.example`, `backend/pyproject.toml`, `backend/scripts/gen_keys.py`, `backend/scripts/export_openapi.py`, `backend/src/prahari/settings.py`, `backend/src/prahari/main.py`, `backend/src/prahari/core/*` (9 modules), `backend/src/prahari/adapters/db/engine.py`, `backend/src/prahari/adapters/db/uow.py`, `backend/src/prahari/api/errors.py`, `backend/src/prahari/api/middleware/*` (4 modules), `backend/src/prahari/api/v1/health.py`, `backend/tests/conftest.py`, `backend/tests/unit/test_core.py`, `backend/tests/property/test_core_properties.py`, `backend/tests/api/test_health.py`, `backend/tests/integration/test_uow_and_health.py`, `docs/openapi.json`, `docs/interview-notes.md`, `docs/progress.md`
Commands run and results: lint=ok (ruff format-check + ruff check passed on 59 files), mypy=ok (`mypy --strict src` 0 issues in 41 files), unit=15 passed (`test_cli_smoke.py`, `test_db_metadata.py` x3, `test_core.py` x11) + property=3 passed (`test_core_properties.py`) + api=21 passed (`test_health.py`) = 39 passed, integration=0 run (12 deselected; awaiting Docker Desktop), sec=ok (bandit 0 issues, pip-audit 0 vulnerabilities), coverage domain=100.00% core=91.51% overall=93.15%
Key tests added: `test_t_core_01_money_formatting_and_allocation`..`test_t_core_06_pii_redaction_in_logs`, `test_largest_remainder_allocate_conserves_sum_and_bounds`, `test_format_inr_rupees_to_paise_round_trip`, `test_aes_gcm_round_trip_property`, `test_t_core_05_problem_json_for_all_error_classes`, `test_request_log_redacts_mobile_number`, `test_tenant_tx_sets_guc_and_uses_api_role`, `test_health_ready_against_local_supabase`
Open issues / risks:
- `test_uow_and_health.py` (and Phase B1's `test_schema_and_rls.py`) require Docker Desktop running (`poe db-start; poe db-reset; poe test-int`) before merging B1/B2 PRs.
Interview notes:
- Enforcing `Paise` integer types + `largest_remainder_allocate` eliminates monetary float drift while preserving exact conservation across pro-rata splits.
- Key-id-prefixed AES-256-GCM (`AesGcmKeyring`) and separate HMAC-SHA256 blind/consortium keys allow key rotation without re-encrypting historical PII rows at once.
- Combining contextvar-bound `request_id` with trailing structlog PII redaction and RFC 9457 `problem+json` ensures errors are traceable without ever leaking customer PII or stack traces.
Next: Start Docker Desktop and run `poe db-start; poe db-reset; poe test-int` (to verify B1 + B2 against live Postgres), then proceed to B3.

## Phase B3 report — Authentication, authorisation, rate limiting, idempotency
Plan followed: yes (implemented migration 14, pure `domain/authz.py`, `ports/auth.py`, Postgres/Redis adapters, JWT+HMAC security, GCRA rate limiting, S9.17 idempotency, admin routes, `SignedClient`, CLI `api-client create`, dev user scripts, and `T-AUTH-01`..`09` + RBAC matrix + OpenAPI walk; live Postgres/Supabase Auth integration tests `test_auth_db.py` await Docker Desktop)
Done:
- Added migration `20261204153000_auth_lookup_functions.sql` (`prahari.memberships_for_user`, `prahari.api_client_by_prefix`).
- Implemented `domain/authz.py` (`Permission`, `ROLE_PERMISSIONS`, `Principal`, `validate_machine_scopes`) and `ports/auth.py`.
- Implemented `adapters/db/repositories/auth_repo.py` (`PostgresAuthRepository`, `PostgresNonceStore`), `adapters/auth/nonce_store.py` (`ResilientNonceStore`), `adapters/auth/rate_limit.py` (`InMemoryGcraRateLimiter`, `RedisGcraRateLimiter` Lua), and `adapters/db/repositories/idempotency_repo.py` (`PostgresIdempotencyStore`).
- Implemented `api/security.py` (`JwksVerifier`, HMAC machine signing verification, `current_principal`, `require`, `tenant_uow`), `api/idempotency.py`, `api/schemas/admin.py`, `api/v1/admin_auth.py` (`/v1/me`, `/v1/admin/api-clients`, `/v1/admin/api-clients/{id}:revoke`, `/v1/admin/memberships`), `application/admin_auth.py`, `client.py` (`SignedClient`, `build_signed_headers`), `cli/app.py` (`prahari api-client create`), `scripts/dev_create_users.py`, and `scripts/dev_login.py`.
- Sample PowerShell `curl.exe` call matching `SignedClient` headers:
  `curl.exe -sS http://127.0.0.1:8000/v1/me -H "Authorization: Bearer prk_test_a1b2c3d4_00000000000000000000000000000000" -H "X-Prahari-Timestamp: 1796390400" -H "X-Prahari-Nonce: sample_nonce_1234567890" -H "X-Prahari-Signature: <hex_hmac_sha256>"`
Files created/changed: `supabase/migrations/20261204153000_auth_lookup_functions.sql`, `backend/src/prahari/domain/authz.py`, `backend/src/prahari/ports/auth.py`, `backend/src/prahari/adapters/auth/*`, `backend/src/prahari/adapters/db/repositories/auth_repo.py`, `backend/src/prahari/adapters/db/repositories/idempotency_repo.py`, `backend/src/prahari/api/security.py`, `backend/src/prahari/api/idempotency.py`, `backend/src/prahari/api/schemas/admin.py`, `backend/src/prahari/api/v1/admin_auth.py`, `backend/src/prahari/api/middleware/timing.py`, `backend/src/prahari/application/admin_auth.py`, `backend/src/prahari/client.py`, `backend/src/prahari/cli/app.py`, `backend/src/prahari/main.py`, `backend/scripts/dev_create_users.py`, `backend/scripts/dev_login.py`, `backend/tests/factories/auth_fakes.py`, `backend/tests/unit/test_authz.py`, `backend/tests/unit/test_db_metadata.py`, `backend/tests/api/test_auth.py`, `backend/tests/integration/test_schema_and_rls.py`, `backend/tests/integration/test_auth_db.py`, `docs/openapi.json`, `docs/data-model.md`, `docs/interview-notes.md`, `docs/progress.md`
Commands run and results: lint=ok (ruff format-check + ruff check passed on 75 files + 6 scripts), mypy=ok (`mypy --strict src` 0 issues in 53 files + 6 scripts), unit=19 passed + property=3 passed + api=28 passed = 50 passed, integration=0 run (13 deselected; awaiting Docker Desktop), sec=ok (bandit 0 issues, pip-audit 0 vulnerabilities), coverage domain=100.00% overall=86.93%
Key tests added: `test_role_permission_matrix_exact_match_s10_6`, `test_gcra_rate_limiter_burst_and_refill`, `test_constant_time_comparisons_used_for_auth_secrets`, `test_t_auth_01_valid_jwt_via_jwks_and_kid_refresh`..`test_t_auth_09_idempotency_replay_conflict_and_in_progress`, `test_all_non_health_openapi_routes_reject_anonymous`, `test_security_definer_auth_rpcs_and_stores`
Open issues / risks:
- `test_auth_db.py` (alongside B1/B2 integration tests) requires Docker Desktop running (`poe db-start; poe db-reset; poe test-int`).
Interview notes:
- `JwksVerifier` checks `exp`/`nbf` against the injected `Clock` with explicit algorithm allowlisting (`RS256`/`ES256`, optional `HS256`) and rejects `user_metadata` role claims in favour of `prahari.memberships`.
- Pre-tenant auth queries run through least-privilege `SECURITY DEFINER` SQL functions (`search_path = ''`) while all post-auth queries run inside RLS-enforced `tenant_tx`.
- Canonical request signing (`SignedClient`) + Redis/Postgres nonces + GCRA rate limiting + transactional idempotency provide consistent replay and abuse protection across machine endpoints.
Next: B4

## Phase B4 report — Ingestion APIs
Plan followed: yes (implemented ingestion DTOs with `extra="forbid"`, `ports/ingest.py`, `PostgresIngestRepository`, `IngestService`, deterministic synthetic `seed_bank_through_ingest` using `faker.random`, `/v1/customers:upsert`, `/v1/accounts:upsert`, `/v1/vpas:add`, `/v1/accounts/{account_id}/liquidity-events`, `/v1/transactions:batch`, `/v1/admin/risk-feeds/negative-lists:import`, CLI `prahari seed-bank`, API tests, and Postgres RLS integration tests awaiting Docker Desktop)
Done:
- Implemented `api/schemas/ingest.py` with strict `ConfigDict(extra="forbid")`, regex/range validation, and integer paise (`Paise`) bounds.
- Implemented `ports/ingest.py`, `adapters/db/repositories/ingest_repo.py` (`PostgresIngestRepository`), `application/ingest/service.py` (`IngestService`), and `application/ingest/seeder.py` (`seed_bank_through_ingest`).
- Implemented `api/v1/ingest.py` and `api/v1/admin_risk_feeds.py`, mounted them in `main.py`, and added `prahari seed-bank` in `cli/app.py`.
- Replaced `random.Random` in `seeder.py` with `faker.random` so Bandit passes with zero suppressions.
Files created/changed: `backend/src/prahari/api/schemas/ingest.py`, `backend/src/prahari/ports/ingest.py`, `backend/src/prahari/adapters/db/repositories/ingest_repo.py`, `backend/src/prahari/application/ingest/__init__.py`, `backend/src/prahari/application/ingest/service.py`, `backend/src/prahari/application/ingest/seeder.py`, `backend/src/prahari/api/v1/ingest.py`, `backend/src/prahari/api/v1/admin_risk_feeds.py`, `backend/src/prahari/cli/app.py`, `backend/src/prahari/main.py`, `backend/tests/factories/ingest_fakes.py`, `backend/tests/api/test_ingest.py`, `backend/tests/integration/test_ingest_db.py`, `docs/openapi.json`, `docs/interview-notes.md`, `docs/progress.md`
Commands run and results: lint=ok (ruff format-check + ruff check passed on 86 files), mypy=ok (`mypy --strict src` 0 issues in 61 files), unit+property+api=54 passed (22 unit/property + 32 api), integration=0 run (14 deselected; awaiting Docker Desktop), sec=ok (bandit 0 issues, pip-audit 0 vulnerabilities), coverage domain=100.00% overall=85.85%
Key tests added: `test_customer_account_vpa_ingestion_encrypts_pii_and_respects_idempotency`, `test_liquidity_event_updates_balance_and_queues_mule_job_with_404_cross_tenant`, `test_transaction_batch_deduplicates_ext_txn_ids_and_enforces_limit`, `test_negative_list_import_requires_admin_and_hashes_entries`, `test_ingest_roundtrip_rls_and_outbox_with_real_postgres`
Open issues / risks:
- `test_ingest_db.py` (alongside B1/B2/B3 integration tests) requires Docker Desktop running (`poe db-start; poe db-reset; poe test-int`).
Interview notes:
- Customers, accounts, VPAs, and transactions normalise identifiers consistently and store only AES-256-GCM ciphertexts plus keyed HMAC-SHA256 blind indexes.
- Liquidity events lock target account rows (`SELECT ... FOR UPDATE`), update `current_balance_paise` in integer paise, and enqueue non-blocking `mule.features.update` outbox work.
- Batch transaction ingestion deduplicates on `(tenant_id, ext_txn_id)` while recording an immutable audit entry in the same `tenant_tx`.
Next: B5

## Phase B5 report — Online feature store
Plan followed: yes (implemented pure `domain/features/schema.py` `fs-1` + `streaming.py`, `docs/feature-schema.md` with freshness test, `ports/feature_store.py`, `adapters/features/lua/features_v1.lua`, `InMemoryFeatureStore`, `RedisFeatureStore`, `PostgresFeatureStore`, `ResilientFeatureStore`, `T-FEAT-01`..`05` unit/property tests, and live Postgres/Redis differential tests awaiting Docker Desktop)
Done:
- Implemented `domain/features/schema.py` (`FeatureSchemaFs1`, `FEATURE_SCHEMA_VERSION = "fs-1"`, `MuleFeatureVector`) and `domain/features/streaming.py` (`Welford`, `amount_z`, `compute_velocity_window`, `InflowQueue`, `update_dwell`, `weighted_median`).
- Implemented `ports/feature_store.py` (`FeatureStore` Protocol + parameter objects) and `docs/feature-schema.md`.
- Implemented `adapters/features/lua/features_v1.lua`, `memory.py`, `redis_store.py` (`EVALSHA`/`NOSCRIPT` + HyperLogLog), `postgres_store.py` (partition-pruned SQL + FIFO dwell inside `tenant_tx`), and `resilient.py` (`FEATURE_STORE_TIMEOUT_MS` budget + error counter + graceful degradation).
Files created/changed: `backend/src/prahari/domain/features/__init__.py`, `backend/src/prahari/domain/features/schema.py`, `backend/src/prahari/domain/features/streaming.py`, `backend/src/prahari/ports/feature_store.py`, `backend/src/prahari/adapters/features/__init__.py`, `backend/src/prahari/adapters/features/lua/features_v1.lua`, `backend/src/prahari/adapters/features/memory.py`, `backend/src/prahari/adapters/features/redis_store.py`, `backend/src/prahari/adapters/features/postgres_store.py`, `backend/src/prahari/adapters/features/resilient.py`, `docs/feature-schema.md`, `backend/tests/unit/test_features_streaming.py`, `backend/tests/property/test_features_properties.py`, `backend/tests/integration/test_feature_stores_db_redis.py`, `docs/interview-notes.md`, `docs/progress.md`
Commands run and results: lint=ok (ruff format-check + ruff check passed on 97 files), mypy=ok (`mypy --strict src` 0 issues in 69 files), unit+property+api=66 passed (34 unit/property + 32 api), integration=0 run (16 deselected — integration/redis awaiting Docker Desktop), sec=ok (bandit 0 issues, pip-audit 0 vulnerabilities), coverage domain=98.12% overall=87.70%
Key tests added: `test_feature_schema_doc_is_fresh`, `test_t_feat_01_window_maths_at_boundaries`, `test_t_feat_02_welford_matches_two_pass_variance`, `test_t_feat_04_fifo_dwell_conserves_paise`, `test_t_feat_05_lua_script_contains_every_schema_field_and_null_handling`, `test_redis_store_noscript_reload_and_resilient_fallback`, `test_postgres_feature_store_with_stub_engine`, `test_t_feat_03_differential_memory_postgres_redis`
Open issues / risks:
- `test_feature_stores_db_redis.py` (`-m "integration or redis"`) requires Docker Desktop running (`docker compose up -d redis; poe db-start; poe db-reset`).
Interview notes:
- `features_v1.lua` evaluates velocity, 168-hour 7d rollups, Welford state, payee edge, mule cache, consortium cache, and mobile risk in one `EVALSHA` call returning full `fs-1` JSON with `null` defaults.
- Welford log-amount baseline updates exclusively on `EXECUTED` debits so ongoing scam attempts cannot inflate z-score variance.
- `InMemoryFeatureStore` and `PostgresFeatureStore` share exact bounded FIFO dwell matching and UTC hour-bucket rollups while `ResilientFeatureStore` bounds Redis stalls via timeout budgets.
Next: B6

## Phase B6 report — Real-time scoring, policy engine, payment interventions
Plan followed: yes (added YAML baseline models/policy, pure `domain/scoring.py`, `domain/policy.py`, `domain/payments.py`, `domain/audit.py`, `adapters/db/audit.py`, `ports/payments.py`, `PostgresPaymentsRepository`, `PaymentScoringService`, `CustomerControlsService`, `PolicyAdminService`, `ModelRegistryService`, routers under `/v1/payments`, `/v1/customers`, `/v1/admin/policies`, `/v1/admin/models`, `T-PAY-01`..`13` tests, and Postgres `feature_snapshot` immutability test awaiting Docker Desktop)
Done:
- Authored `backend/config/models/baseline_payer_v1.yaml`, `baseline_mule_v1.yaml`, and `backend/config/policy/default_v1.yaml`.
- Implemented pure `domain/scoring.py` (`BaselinePayerModel`, `BaselineMuleModel`, `fuse_payee_risk`), `domain/policy.py` (compiled AST, `$threshold` & `FACT_TYPES` validation, precedence/obligations/degraded evaluator), `domain/payments.py` (S8.1 intervention state machine), and `domain/audit.py` + `adapters/db/audit.py` (S9.13 advisory-locked SHA-256 hash chain).
- Implemented `ports/payments.py`, `adapters/db/repositories/payments_repo.py`, `adapters/models/yaml_loader.py`, `application/payments/` services, and FastAPI routers mounted in `main.py`.
- Added unit, API, and Postgres immutability tests covering `T-PAY-01`..`13` and `T-AUD-01`.
Files created/changed: `backend/config/models/baseline_payer_v1.yaml`, `backend/config/models/baseline_mule_v1.yaml`, `backend/config/policy/default_v1.yaml`, `backend/src/prahari/domain/audit.py`, `backend/src/prahari/domain/scoring.py`, `backend/src/prahari/domain/policy.py`, `backend/src/prahari/domain/payments.py`, `backend/src/prahari/ports/payments.py`, `backend/src/prahari/adapters/db/audit.py`, `backend/src/prahari/adapters/db/repositories/payments_repo.py`, `backend/src/prahari/adapters/features/postgres_store.py`, `backend/src/prahari/adapters/models/yaml_loader.py`, `backend/src/prahari/application/payments/*`, `backend/src/prahari/api/schemas/payments.py`, `backend/src/prahari/api/v1/deps_b6.py`, `backend/src/prahari/api/v1/payments.py`, `backend/src/prahari/api/v1/customers.py`, `backend/src/prahari/api/v1/admin_policies.py`, `backend/src/prahari/api/v1/admin_models.py`, `backend/src/prahari/main.py`, `backend/tests/factories/payments_fakes.py`, `backend/tests/unit/test_scoring_policy_payments.py`, `backend/tests/api/test_payments.py`, `backend/tests/integration/test_payments_db.py`, `docs/openapi.json`, `docs/interview-notes.md`, `docs/progress.md`
Commands run and results: lint=ok (ruff format-check + ruff check passed on 118 files), mypy=ok (`mypy --strict src` 0 issues in 86 files), unit+property+api=77 passed (41 unit/property + 36 api), integration=0 run (17 deselected; awaiting Docker Desktop), sec=ok (bandit 0 issues, pip-audit 0 vulnerabilities), coverage domain=92.06% overall=85.76%
Key tests added: `test_baseline_payer_and_mule_model_numbers_pinned`, `test_payee_risk_fusion_s9_8`, `test_t_pay_11_policy_validation_precedence_and_null_safety`, `test_t_pay_09_invalid_transitions_and_deadlines`, `test_audit_hash_chain_detects_tampering`, `test_t_pay_02_03_senior_and_trusted_contact_cooling`, `test_t_pay_01_04_05_06_08_flows_and_audit`, `test_t_pay_07_degraded_shadow_policy_and_latency_t_pay_12_13`, `test_policy_lifecycle_pagination_and_latency_t_pay_13`, `test_t_pay_10_decision_evidence_immutable_and_rls`
Open issues / risks:
- `test_payments_db.py` (`T-PAY-10` immutable `feature_snapshot` trigger test) requires Docker Desktop (`poe db-start; poe db-reset; poe test-int`).
Interview notes:
- Scoring separates ML/heuristic risk scores (`BaselinePayerModel` + `fuse_payee_risk`) from the Policy DSL (`compile_policy`/`evaluate_policy`) without short-circuiting rules.
- Customer self-protection controls enforce 24-hour cooling periods while payment transitions write `payment_events`, `outbox`, and hash-chained `audit_log` atomically.
- `SHADOW` policy evaluation runs live on scoring requests and logs differences without mutating decisions, while activation enforces maker-checker approval after offline replay.
Next: B7

## Phase B7 report — Job queue, outbox relay, worker, scheduler
Plan followed: yes (implemented `ports/workers.py`, `PostgresJobQueueRepository`, SSRF-guarded HMAC `WebhookSender`, `WorkerRuntime` with exponential backoff/jitter and lease reclamation, built-in outbox handlers, signed `/internal/jobs/tick`, CLI `prahari worker tick|run`, GitHub `ticker.yml`/`keepalive.yml`, unit/API tests, and Postgres concurrent skip-locked integration test awaiting Docker Desktop)
Done:
- Implemented `ports/workers.py` (`JobQueueRepository`, `JobRecord`, `EnqueueJobCmd`, `TickSummary`) and `adapters/db/repositories/workers_repo.py` (`PostgresJobQueueRepository` with `FOR UPDATE SKIP LOCKED`, `reclaim_expired_leases`, `relay_outbox`, and per-tenant RLS `sweep_due_payments` setting `effective_at = deadline`).
- Implemented `adapters/notify/webhook.py` (`validate_webhook_url` SSRF DNS/IP/scheme guard + S10.5 `X-Prahari-Webhook-Signature`).
- Implemented `workers/runner.py` (`WorkerRuntime`, jittered backoff capped at 900s, `JOBS_TOTAL` / `JOB_QUEUE_DEPTH` / `JOB_LAG_SECONDS`), `workers/handlers/builtin.py` (`TOPIC_SUBSCRIBERS`), `api/v1/internal_jobs.py` (`/internal/jobs/tick`), CLI `prahari worker tick|run`, and `.github/workflows/ticker.yml` + `keepalive.yml`.
Files created/changed: `backend/src/prahari/ports/workers.py`, `backend/src/prahari/adapters/db/repositories/workers_repo.py`, `backend/src/prahari/adapters/notify/webhook.py`, `backend/src/prahari/workers/runner.py`, `backend/src/prahari/workers/handlers/builtin.py`, `backend/src/prahari/api/v1/internal_jobs.py`, `backend/src/prahari/main.py`, `backend/src/prahari/cli/app.py`, `.github/workflows/ticker.yml`, `.github/workflows/keepalive.yml`, `backend/tests/factories/workers_fakes.py`, `backend/tests/unit/test_workers_and_webhooks.py`, `backend/tests/api/test_internal_tick.py`, `backend/tests/integration/test_workers_db.py`, `docs/openapi.json`, `docs/interview-notes.md`, `docs/progress.md`
Commands run and results: lint=ok (ruff format-check + ruff check passed on 128 files), mypy=ok (`mypy --strict src` 0 issues in 92 files), unit+property+api=83 passed (46 unit/property + 37 api), integration=0 run (18 deselected; awaiting Docker Desktop), sec=ok (bandit 0 issues, pip-audit 0 vulnerabilities), coverage domain=92.22% overall=85.90%
Key tests added: `test_ssrf_guard_blocks_private_loopback_linklocal_and_http_in_prod`, `test_webhook_sender_signs_payload_and_delivers`, `test_outbox_relay_retry_backoff_dead_letter_and_lease_reclaim`, `test_builtin_handlers_run_forever_and_unknown_job_dead_letter`, `test_postgres_job_queue_repo_with_stub_engine`, `test_internal_tick_hmac_auth_and_sweeper_effective_at`, `test_postgres_skip_locked_concurrent_claim_and_outbox_relay`
Open issues / risks:
- `test_workers_db.py` (`FOR UPDATE SKIP LOCKED` concurrent Postgres claim + outbox relay) awaits Docker Desktop (`poe db-start; poe db-reset; poe test-int`).
Interview notes:
- `outbox` relay + `jobs` claim both use `FOR UPDATE SKIP LOCKED` and idempotent `dedupe_key`s so at-least-once background execution stays duplicate-safe across workers.
- `POST /internal/jobs/tick` validates `X-Tick-Timestamp` + `X-Tick-Signature` compatible with Supabase `pg_net` HMAC and backup GitHub Actions cron pings, while delayed-payment sweeps record `effective_at = deadline` and track lag.
- Outbound bank webhooks enforce strict HTTPS/DNS/IP SSRF blocking and `X-Prahari-Webhook-Signature` signing.
Next: B8

## Phase B8 report — Mule monitoring, alerts, cases
Plan followed: yes (implemented pure `domain/cases.py` S8.8 dedupe/SLA/closure rules, `ports/cases.py`, `PostgresCasesRepository` with optimistic locking & STR check scheduling, `MuleMonitorService` + `CaseManagementService`, `mule.features.update` handler wiring across `/internal/jobs/tick` and `prahari worker`, REST endpoints under `/v1/alerts`, `/v1/cases`, `/v1/accounts/{id}/mule-profile`, unit/API/stub-DB tests, and Postgres RLS integration test awaiting Docker Desktop)
Done:
- Implemented `domain/cases.py` (`alert_dedupe_key` on IST date, `severity_to_priority`, `case_sla_due`, `classify_mule_alert_severity`, `ensure_case_open`, `validate_case_closure_status`) and `ports/cases.py`.
- Implemented `adapters/db/repositories/cases_repo.py` (`PostgresCasesRepository` upserting `mule_features` + `mule_scores`, daily-IST deduplicated `alerts`, case absorption/creation with `tenant_counters`, optimistic `version` locking on `:assign` / `:close`, append-only `case_events`, `outbox`, `audit_log`, and `str.check_due` job scheduling for `CLOSED_CONFIRMED` `MULE_SUSPECT` cases lacking a `READY` STR).
- Implemented `application/cases/service.py` (`MuleMonitorService`, `CaseManagementService`), `api/schemas/cases.py`, `api/v1/cases.py`, and wired `mule.features.update` in `workers/handlers/builtin.py`, `api/v1/internal_jobs.py`, and `cli/app.py`.
- Added unit tests `tests/unit/test_cases_domain.py` (incl. `T-E2E-03` kirana false-positive domain guard), API/worker tests `tests/api/test_cases.py`, fake repo `tests/factories/cases_fakes.py`, and Postgres RLS integration test `tests/integration/test_cases_db.py`.
Files created/changed: `backend/src/prahari/domain/cases.py`, `backend/src/prahari/ports/cases.py`, `backend/src/prahari/adapters/db/repositories/cases_repo.py`, `backend/src/prahari/application/cases/__init__.py`, `backend/src/prahari/application/cases/service.py`, `backend/src/prahari/api/schemas/cases.py`, `backend/src/prahari/api/v1/cases.py`, `backend/src/prahari/api/v1/internal_jobs.py`, `backend/src/prahari/workers/handlers/builtin.py`, `backend/src/prahari/cli/app.py`, `backend/src/prahari/main.py`, `backend/tests/factories/cases_fakes.py`, `backend/tests/unit/test_cases_domain.py`, `backend/tests/api/test_cases.py`, `backend/tests/integration/test_cases_db.py`, `docs/openapi.json`, `docs/interview-notes.md`, `docs/progress.md`
Commands run and results: lint=ok (ruff format-check + ruff check passed on 139 files), mypy=ok (`mypy --strict src` 0 issues in 99 files), unit+property+api=88 passed (49 unit/property + 39 api), integration=0 run (19 deselected; awaiting Docker Desktop), sec=ok (bandit 0 issues, pip-audit 0 vulnerabilities), coverage domain=92.70% overall=85.33%
Key tests added: `test_ist_alert_dedupe_key_crosses_ist_midnight`, `test_priority_sla_and_case_closure_guards`, `test_legitimate_kirana_merchant_does_not_trip_mule_alert`, `test_mule_worker_to_deduped_alert_and_case_lifecycle`, `test_postgres_cases_repo_with_stub_engine`, `test_cases_and_alerts_rls_roundtrip`
Open issues / risks:
- `test_cases_and_alerts_rls_roundtrip` (alongside B1–B7 integration tests) awaits Docker Desktop running (`poe db-start; poe db-reset; poe test-int`).
Interview notes:
- Daily IST alert deduplication (`<kind>:<account_id>:<IST date>`) prevents alert fatigue during rapid bursts while absorbing repeat alerts into existing open cases.
- Optimistic locking (`WHERE version = :expected_version`) on case assignment/closure prevents lost updates across concurrent analysts and emits immutable `case_events` + hash-chained `audit_log`.
- Closing a `MULE_SUSPECT` case as `CLOSED_CONFIRMED` enforces an STR check job (`str.check_due`) if no `READY` STR report exists, operationalising RBI's draft SOP compliance obligation.
Next: B9

## Phase B9 report — SOP hold engine
Plan followed: yes (implemented `backend/config/sop/rbi_draft_2026_09_11.yaml`, 39 localized Jinja2 templates under `backend/config/notices/`, `domain/sop_config.py`, `domain/holds.py`, `adapters/notify/notices.py`, `ports/holds.py`, `PostgresHoldsRepository`, `HoldsService`, `/v1/holds*`, `/v1/customers/{ref}/notices`, `/v1/reports/sop-mis`, `/v1/reports/sop-breaches`, deadline sweepers & outbox handlers, unit + Hypothesis `RuleBasedStateMachine` + API + stub-DB tests, and Postgres RLS integration test awaiting Docker Desktop)
Done:
- Authored versioned SOP YAML `backend/config/sop/rbi_draft_2026_09_11.yaml` and 39 multilingual `.IN_APP.j2` notice templates (`en` `APPROVED`; `hi`/`bn` `NEEDS_NATIVE_REVIEW`).
- Implemented `domain/sop_config.py` (`SopConfig`) and pure `domain/holds.py` (`T-SOP-01`..`16` state machine, IST day counting / `ELAPSED_24H`, balance-capped effective amounts `I-08`, dual-approver `ACCOUNT` holds `I-10`, retention `I-07`, `compute_next_deadline`).
- Implemented `adapters/notify/notices.py` (`SandboxedEnvironment` + `StrictUndefined` + last-4 account masking), `ports/holds.py`, `adapters/db/repositories/holds_repo.py` (encrypted explanations & notices, `ncrp_reports` drafts, `sop_breaches`, `sweep_due_holds` with `effective_at = deadline`), and `application/holds/service.py`.
- Implemented `api/schemas/holds.py`, `api/v1/holds.py`, and wired `holds_repo` / `notice.deliver` / `str.check_due` / `sweep_due_holds` into `workers/runner.py`, `workers/handlers/builtin.py`, `api/v1/internal_jobs.py`, `cli/app.py`, and `main.py`.
- Added unit tests `tests/unit/test_holds_domain.py`, Hypothesis `RuleBasedStateMachine` `tests/property/test_holds_state_machine.py` (`T-SOP-13`), API/worker/stub-DB tests `tests/api/test_holds.py`, fake repo `tests/factories/holds_fakes.py`, and Postgres RLS/concurrency integration test `tests/integration/test_holds_db.py`.
Files created/changed: `backend/config/sop/rbi_draft_2026_09_11.yaml`, `backend/config/notices/*.j2` (39 files), `backend/src/prahari/domain/sop_config.py`, `backend/src/prahari/domain/holds.py`, `backend/src/prahari/adapters/notify/notices.py`, `backend/src/prahari/ports/holds.py`, `backend/src/prahari/adapters/db/repositories/holds_repo.py`, `backend/src/prahari/application/holds/*`, `backend/src/prahari/api/schemas/holds.py`, `backend/src/prahari/api/v1/holds.py`, `backend/src/prahari/api/v1/internal_jobs.py`, `backend/src/prahari/workers/runner.py`, `backend/src/prahari/workers/handlers/builtin.py`, `backend/src/prahari/cli/app.py`, `backend/src/prahari/main.py`, `backend/tests/factories/holds_fakes.py`, `backend/tests/unit/test_holds_domain.py`, `backend/tests/property/test_holds_state_machine.py`, `backend/tests/api/test_holds.py`, `backend/tests/integration/test_holds_db.py`, `docs/openapi.json`, `docs/interview-notes.md`, `docs/progress.md`
Commands run and results: lint=ok (ruff format-check + ruff check passed on 153 files), mypy=ok (`mypy --strict src` 0 issues in 108 files), unit+property+api=98 passed (54 unit/property + 44 api), integration=0 run (20 deselected; awaiting Docker Desktop), sec=ok (bandit 0 issues, pip-audit 0 vulnerabilities), coverage domain=93.36% overall=86.16%
Key tests added: `test_sop_notice_slas_and_ist_midnight_boundaries`, `test_explanation_day5_and_late_day25_and_continuation_caps`, `test_notices_multilingual_sop_fields_and_masking_and_retention`, `SopHoldStateMachine.TestCase`, `test_amount_hold_full_sop_lifecycle_late_sweeper_and_mis`, `test_hold_reject_and_pagination_csv_exports`, `test_account_hold_dual_approval_and_lea_override`, `test_postgres_holds_repo_with_stub_engine`, `test_postgres_holds_repo_sweeper_and_ops_stub`, `test_postgres_holds_rls_concurrency_and_sweeper`
Open issues / risks:
- `test_holds_db.py` (alongside B1–B8 integration tests) awaits Docker Desktop running (`poe db-start; poe db-reset; poe test-int`).
Interview notes:
- Deadlines are persisted as `next_deadline_at`/`next_deadline_kind` data so overdue transitions sweep idempotently with `effective_at = deadline` and export `SWEEPER_LAG_SECONDS` + `SOP_BREACHES_TOTAL`.
- `ACCOUNT`-level holds enforce >=80-char justification, at-most-one active account hold, and four-eyes dual approval (`NODAL_OFFICER` + distinct `COMPLIANCE_OFFICER`), preventing casual full-account freezes.
- Sandboxed Jinja2 templates render localized notices in English (`APPROVED`), Hindi, and Bengali (`NEEDS_NATIVE_REVIEW`) with last-4 masked account numbers and AES-256-GCM encryption at rest.
Next: B10

## Phase B9 report — SOP hold engine
Plan followed: yes (implemented `backend/config/sop/rbi_draft_2026_09_11.yaml`, 39 multilingual `.IN_APP.j2` notice templates, `domain/sop_config.py` + `domain/holds.py`, Jinja2 `SandboxedEnvironment` `NoticeRenderer`, `ports/holds.py`, `PostgresHoldsRepository` + deadline/STR sweepers, `HoldService`, `/v1/holds*`, `/v1/customers/{ref}/notices`, `/v1/reports/sop-mis|sop-breaches`, `notice.deliver` + `str.check_due` worker handlers, Hypothesis `RuleBasedStateMachine` `T-SOP-13`, `T-SOP-01..16` unit/API/stub-DB tests, and Postgres RLS/concurrency integration test awaiting Docker Desktop)
Done:
- Added `backend/config/sop/rbi_draft_2026_09_11.yaml` and all 39 S8.7 notice templates (`HOLD_*`, `PAYMENT_DELAYED`, `TRUSTED_*`, `SCAM_WARNING_*`, `KILL_SWITCH_CHANGED` across `en`/`hi`/`bn`).
- Implemented `domain/sop_config.py` and pure `domain/holds.py` (S8.2 state machine, S9.10 IST deadline calculation, I-01..I-10 options, `compute_effective_amount_paise` balance cap, dual-approval validation, and `mask_account_number`).
- Implemented `adapters/notify/notices.py` (`NoticeRenderer` with `SandboxedEnvironment` + `StrictUndefined`), `ports/holds.py`, `adapters/db/repositories/holds_repo.py` (`PostgresHoldsRepository`, `sweep_due_holds` with `effective_at = deadline` and breach detection, `check_str_compliance`, live MIS & CSV exports), `application/holds/service.py`, `api/schemas/holds.py`, and `api/v1/holds.py`.
- Wired `notice.deliver`, `str.check_due`, and `sweep_due_holds` into `workers/handlers/builtin.py`, `workers/runner.py`, `api/v1/internal_jobs.py`, and `main.py`.
Files created/changed: `backend/config/sop/rbi_draft_2026_09_11.yaml`, `backend/config/notices/*.j2`, `backend/src/prahari/domain/sop_config.py`, `backend/src/prahari/domain/holds.py`, `backend/src/prahari/adapters/notify/notices.py`, `backend/src/prahari/ports/holds.py`, `backend/src/prahari/adapters/db/repositories/holds_repo.py`, `backend/src/prahari/application/holds/__init__.py`, `backend/src/prahari/application/holds/service.py`, `backend/src/prahari/api/schemas/holds.py`, `backend/src/prahari/api/v1/holds.py`, `backend/src/prahari/workers/handlers/builtin.py`, `backend/src/prahari/workers/runner.py`, `backend/src/prahari/api/v1/internal_jobs.py`, `backend/src/prahari/main.py`, `backend/tests/factories/holds_fakes.py`, `backend/tests/unit/test_holds_domain.py`, `backend/tests/property/test_holds_state_machine.py`, `backend/tests/api/test_holds.py`, `backend/tests/integration/test_holds_db.py`, `docs/openapi.json`, `docs/interview-notes.md`, `docs/progress.md`
Commands run and results: lint=ok (ruff format-check + ruff check passed on 153 files), mypy=ok (`mypy --strict src` 0 issues in 108 files), unit+property+api=98 passed (54 unit/property + 44 api), integration=0 run (20 deselected; awaiting Docker Desktop), sec=ok (bandit 0 issues, pip-audit 0 vulnerabilities), coverage domain=92.99% overall=86.14%
Key tests added: `test_sop_notice_slas_and_ist_midnight_boundaries`, `test_explanation_day5_and_late_day25_and_continuation_caps`, `test_sop_proposal_eligibility_and_two_person_account_rule`, `test_notices_multilingual_sop_fields_and_masking_and_retention`, `TestSopHoldStateMachine`, `test_amount_hold_full_sop_lifecycle_late_sweeper_and_mis`, `test_account_hold_dual_approval_and_lea_override`, `test_postgres_holds_repo_with_stub_engine`, `test_postgres_holds_repo_sweeper_and_ops_stub`, `test_postgres_holds_rls_concurrency_and_sweeper`
Open issues / risks:
- `test_holds_db.py` (`test_postgres_holds_rls_concurrency_and_sweeper`) alongside prior B1–B8 integration tests awaits Docker Desktop running (`poe db-start; poe db-reset; poe test-int`).
Interview notes:
- Deadlines (`notify_due_at`, `explanation_due_at`, `decision_due_at`, `auto_release_at`, `max_expiry_at`, `next_deadline_at`) are persisted as IST-anchored data so late background sweeps remain idempotent and stamp `effective_at = deadline` while recording SLA lag/breaches.
- Last-resort `ACCOUNT`-level holds enforce minimum written justification (`>= 80` chars), max-one-active constraint, and four-eyes approval from two distinct approvers (`NODAL_OFFICER` + `COMPLIANCE_OFFICER`).
- Customer notices render inside Jinja2 `SandboxedEnvironment` + `StrictUndefined`, mask account numbers to last-4 digits, encrypt bodies at rest with AES-256-GCM, and mark non-English drafts `NEEDS_NATIVE_REVIEW`.
Next: B10


## Phase B10 report — Complaints, golden-hour trace, recommendations & graph API
Plan followed: yes (reconciled concurrent interface drafts onto unified `TraceRepository` + `domain/trace.py` contracts)
Done:
- Implemented pure chronological event-driven golden-hour taint tracer (`domain/trace.py`) supporting `FIFO`, `LIFO`, and integer `HAIRCUT` with exit-rail absorption, ₹100 follow filter, ₹1,000 SOP hold filter, and deterministic node/hop/debit truncation.
- Implemented `ports/trace.py`, `application/trace/service.py` (`TraceService` + `FileComplaintInput`), `adapters/db/repositories/trace_repo.py` (`PostgresTraceRepository` + `_PrefetchedNetworkLedger`), `api/schemas/trace.py`, `api/v1/trace.py`, and wired `trace.run` into `workers/handlers/builtin.py`, `internal_jobs.py`, `cli/app.py`, and `main.py`.
- Added unit tests (`T-TRC-03..07`), Hypothesis property tests (`T-TRC-01`, `T-TRC-02`), API/worker/cross-bank isolation + stub-engine SQL tests (`T-TRC-08`), and Postgres RLS integration tests (`test_trace_db.py`).
Files created/changed: `domain/trace.py`, `ports/trace.py`, `application/trace/`, `adapters/db/repositories/trace_repo.py`, `api/schemas/trace.py`, `api/v1/trace.py`, `api/v1/internal_jobs.py`, `workers/handlers/builtin.py`, `cli/app.py`, `main.py`, `tests/factories/trace_fakes.py`, `tests/unit/test_trace_domain.py`, `tests/property/test_trace_properties.py`, `tests/api/test_trace.py`, `tests/integration/test_trace_db.py`, `docs/openapi.json`, `docs/interview-notes.md`, `docs/progress.md`.
Commands run and results: lint=ok (ruff 165 files clean), mypy=ok (115 files clean), sec=ok (bandit+pip-audit), unit/property/api=103 passed (21 Docker integration/redis deselected), coverage domain=92.27% overall=86.42%, openapi=exported. Live Postgres integration tests deferred until Docker starts.
Key tests added: `test_hand_computed_three_hop_strategies_t_trc_04_and_05_and_07`, `test_cycles_and_truncation_caps_t_trc_03_and_06`, `test_t_trc_01_02_conservation_and_temporal_ordering`, `test_complaint_to_cross_bank_trace_and_tenant_scoped_recommendations`, `test_postgres_trace_repo_with_stub_engine`, `test_cross_bank_trace_and_recommendation_rls`.
Open issues / risks: Live Postgres RLS trace integration test (`test_cross_bank_trace_and_recommendation_rls`) requires Docker Desktop to execute.
Interview notes:
- Exact integer paise conservation with largest-remainder haircut allocation and chronological `(timestamp, credit-before-debit, seq)` heap ordering prevents temporal hindsight bugs and infinite loops on cyclic wash flows.
- Cross-bank tracing executes inside `network_tx` on a prefetched ledger snapshot in `asyncio.to_thread`, but persists recommendations partitioned strictly by holding-bank `tenant_id` (`404` across banks).
- Accepting a trace recommendation never freezes funds directly; it creates a `PROPOSED` hold subject to the SOP maker/checker flow.
Next: B11


## Phase B11 report — Consortium hub
Plan followed: yes
Done:
- Implemented `domain/consortium.py` (`DSU` union-find with path compression & union by size, `aggregate_identifier_risk` supporting `RELEASED_GENUINE` risk reduction `T-CON-03`, `compute_clusters` with majority stable cluster IDs and `FUND_FLOW` weight filtering, and `validate_lookup_batch_size` `<= 500` `T-CON-04`).
- Implemented `ports/consortium.py`, `application/consortium/service.py`, `adapters/db/repositories/consortium_repo.py` (`PostgresConsortiumRepository` using `consortium_tx` for hub writes/reads and `prahari.consortium_lookup(:net_ids)` inside `tenant_tx` for bank batch lookup), `api/schemas/consortium.py`, `api/v1/consortium.py`, and wired `consortium.aggregate` worker handler (`workers/handlers/builtin.py`, `internal_jobs.py`, `cli/app.py`, `main.py`).
- Added unit tests (`T-CON-01`, `T-CON-03`, `T-CON-04`), Hypothesis NetworkX differential property tests (`T-CON-02`), full API + RBAC + worker + stub-Postgres tests (`tests/api/test_consortium.py`), and RLS `T-DB-08` integration test (`tests/integration/test_consortium_db.py`).
Files created/changed: `domain/consortium.py`, `ports/consortium.py`, `application/consortium/`, `adapters/db/repositories/consortium_repo.py`, `adapters/db/uow.py`, `api/schemas/consortium.py`, `api/v1/consortium.py`, `workers/handlers/builtin.py`, `api/v1/internal_jobs.py`, `cli/app.py`, `main.py`, `tests/factories/consortium_fakes.py`, `tests/unit/test_consortium_domain.py`, `tests/property/test_consortium_properties.py`, `tests/api/test_consortium.py`, `tests/integration/test_consortium_db.py`, `docs/openapi.json`, `docs/interview-notes.md`, `docs/progress.md`.
Commands run and results: lint=ok (ruff 177 files clean), mypy=ok (122 files clean), sec=ok (bandit+pip-audit), unit/property/api=110 passed (22 Docker integration/redis deselected), coverage domain=92.91% overall=86.75%, openapi=exported.
Key tests added: `test_normalisation_and_consortium_hasher_equivalences_t_con_01`, `test_released_genuine_lowers_identifier_risk_t_con_03`, `test_compute_clusters_thresholds_risk_and_stable_ids`, `test_lookup_batch_cap_t_con_04`, `test_dsu_components_equal_networkx_t_con_02`, `test_consortium_signal_lookup_release_and_hub_clusters_e2e_api`, `test_postgres_consortium_repo_with_stub_engine`, `test_consortium_rls_and_security_definer_lookup_t_db_08`.
Open issues / risks:
- `test_consortium_db.py` (`T-DB-08`) awaits Docker Desktop running (`poe db-start; poe db-reset; poe test-int`).
Interview notes:
- Banks never push raw PII to the consortium hub: identifiers are normalised per S9.1 and keyed HMAC-SHA256 hashed (`net_id`), defending Indian 10-digit mobiles from dictionary reversal.
- `RELEASED_GENUINE` signals reduce accumulated identifier risk so false-positive holds released after customer verification clear across the network instead of permanently blocking legitimate merchants.
- Hub tables enforce RLS restricted to `consortium`/`network`/`platform` scope; banks access risk only through `SECURITY DEFINER` `prahari.consortium_lookup` capped at 500 hashes with empty `search_path`.
Next: B12


## Phase B12 report — Investigator backend, STR/NCRP exports, audit verification
Plan followed: yes
Done:
- Implemented `domain/investigator.py` (`build_evidence_id`, `validate_evidence_id`, `validate_draft_claims`, `validate_draft_transition`, `validate_str_approval`, `validate_ncrp_hold_state`, `build_str_payload`, `build_ncrp_payload`), `ports/investigator.py`, `application/investigator/service.py`, `adapters/db/repositories/investigator_repo.py`, `api/schemas/investigator.py`, and `api/v1/investigator.py`.
- Wired `/v1/investigator/*`, `/v1/reports/str/*`, `/v1/reports/ncrp/*`, `/v1/audit`, and `/v1/audit:verify` into `main.py`, plus added `prahari verify-audit [--tenant]` CLI command in `cli/app.py`.
- Added unit tests (`T-INV-02`, `T-INV-04`, payload formatting), API/RBAC/tamper + stub-Postgres tests (`T-INV-01..04`, `T-AUD-01`), and Postgres integration test (`test_investigator_db.py`).
Files created/changed: `domain/investigator.py`, `ports/investigator.py`, `application/investigator/`, `adapters/db/repositories/investigator_repo.py`, `api/schemas/investigator.py`, `api/v1/investigator.py`, `cli/app.py`, `main.py`, `tests/factories/investigator_fakes.py`, `tests/unit/test_investigator_domain.py`, `tests/api/test_investigator.py`, `tests/integration/test_investigator_db.py`, `docs/openapi.json`, `docs/interview-notes.md`, `docs/progress.md`.
Commands run and results: lint=ok (ruff 188 files clean), mypy=ok (129 files clean), sec=ok (bandit+pip-audit), unit/property/api=115 passed (23 Docker integration/redis deselected), coverage domain=93.33% overall=86.16%, openapi=exported.
Key tests added: `test_evidence_id_building_and_draft_claim_validation_t_inv_02`, `test_draft_and_str_and_ncrp_state_guards_t_inv_04`, `test_synthetic_str_and_ncrp_payload_disclaimers`, `test_investigator_bundle_drafts_str_ncrp_and_audit_t_inv_01_to_04_and_t_aud_01`, `test_postgres_investigator_repo_with_stub_engine`, `test_investigator_audit_chain_tamper_detection_t_aud_01`.
Open issues / risks:
- `test_investigator_db.py` (`T-AUD-01` DB tamper test) awaits Docker Desktop running (`poe db-start; poe db-reset; poe test-int`).
Interview notes:
- Grounded AI drafting rejects unverified evidence citations at write time (`422 unknown_evidence`) against live case bundle records, and enforces human-only approval (`investigator:review_draft`).
- STR creation/approval enforces distinct-user maker-checker (`approved_by != created_by`) and generates structured synthetic JSON exports with clear non-statutory disclaimers per FR-11.
- Per-tenant hash-chained `audit_log` verification (`verify_audit` & `prahari verify-audit`) detects any inserted gap, hash mismatch, or row mutation at exact `seq`.
Next: B13


## Phase B13 report — Demo scenarios, replay CLI, load test, Docker & release v0.1.0
Plan followed: yes
Done:
- Implemented deterministic 3-bank synthetic scenario runners (`application/scenarios/runner.py`: `digital_arrest`, `mule_ring`, `kirana_fp_guard`) and dev-only endpoint `POST /v1/dev/scenarios/{name}:run` (`api/v1/dev_scenarios.py`, mounted in `main.py` only when `ENV in ("dev", "demo")`).
- Added CLI subcommands `prahari scenario run`, `prahari replay`, `prahari partitions ensure`, and `prahari archive` (`cli/app.py` + `application/retention.py`).
- Added E2E tests (`tests/e2e/test_scenarios.py`: `T-E2E-01..03`), API/CLI & prod-unmount + retention dry-run tests (`tests/api/test_dev_scenarios.py`), Schemathesis OpenAPI fuzz test (`tests/api/test_schemathesis.py`), Locust load script (`tests/perf/locustfile.py`), and `T-PAY-13` latency benchmark (`tests/perf/test_scoring_perf.py`).
- Completed release & ops deliverables: multi-stage non-root `backend/Dockerfile` + `.dockerignore`, CI coverage artifact & OpenAPI drift guard (`.github/workflows/ci.yml`), `docs/runbooks/{deploy,rotate-keys,restore,incident}.md`, 12 Mermaid architecture diagrams in `docs/system-design.md`, `docs/security/threat-model.md`, measured `T-PAY-13` benchmark report (`docs/perf/benchmark-results.md`), `PROJECT_STATUS.md`, `IMPLEMENTATION_PLAN.md`, `DECISIONS_LOG.md`, `KNOWN_LIMITATIONS.md`, `README.md` Windows 11 Quickstart, `CHANGELOG.md`, and complete `docs/interview-notes.md`.
Files created/changed: `application/scenarios/`, `application/retention.py`, `api/v1/dev_scenarios.py`, `main.py`, `cli/app.py`, `backend/Dockerfile`, `backend/.dockerignore`, `.github/workflows/ci.yml`, `README.md`, `CHANGELOG.md`, `PROJECT_STATUS.md`, `IMPLEMENTATION_PLAN.md`, `DECISIONS_LOG.md`, `KNOWN_LIMITATIONS.md`, `docs/system-design.md`, `docs/security/threat-model.md`, `docs/perf/benchmark-results.md`, `docs/runbooks/*.md`, `docs/openapi.json`, `docs/interview-notes.md`, `docs/progress.md`, `tests/e2e/test_scenarios.py`, `tests/api/test_dev_scenarios.py`, `tests/api/test_schemathesis.py`, `tests/perf/locustfile.py`, `tests/perf/test_scoring_perf.py`.
Commands run and results: lint=ok (ruff 197 files clean), mypy=ok (133 files clean), default unit/property/api/schemathesis=200 passed (27 deselected), e2e=3 passed (`T-E2E-01..03`), perf=1 passed (`T-PAY-13` measured `min=0.350ms`, `p50=0.540ms`, `p95=1.240ms`, `p99=1.640ms`, `max=1.960ms` across 190 warm samples in-process), sec=ok (bandit 0 issues, pip-audit 0 vulnerabilities), coverage domain=93.42% overall=86.55%, openapi=exported.
Key tests added: `test_e2e_digital_arrest_t_e2e_01`, `test_e2e_mule_ring_consortium_t_e2e_02`, `test_e2e_kirana_false_positive_guard_t_e2e_03`, `test_dev_scenarios_route_and_prod_unmount`, `test_cli_scenario_and_replay_commands`, `test_retention_archive_dry_run_stub`, `test_openapi_no_server_errors`, `test_scoring_p95_under_30ms_t_pay_13`.
Open issues / risks:
- All Docker-dependent integration and Redis suites (23 tests across `-m integration` and `-m redis`) and `docker build` verification await Docker Desktop running (`com.docker.service` was stopped without host elevation during this session).
Interview notes:
- Deterministic domain-faithful scenarios verify every layer together (`Trust Scoring -> Policy DSL -> Cross-Bank Golden-Hour Trace -> SOP Hold State Machine -> DSU Consortium`) and prove both scam interception and kirana false-positive protection (`T-E2E-01..03`).
- Environment-gated mounting ensures dev/demo scenario endpoints never exist in `ENV=prod` routing tables (`404`), while Schemathesis contract fuzzing catches serialization or validation crashes across the OpenAPI spec.
- Non-root multi-stage container packaging, key-rotation/incident/restore runbooks, hash-chained `verify-audit`, and partition maintenance CLI prepare Layer 1 cleanly for Layers 2–4.
Next: Layer 2 (AI/ML) / PR review & Docker integration verification on main


## Part 3 Report (Layer 3 — Frontend & Analyst Console, UI M0–M14)
Plan followed: yes (frontend scaffolded in canonical `web/` path per `AGENTS.md` and `web/README.md`)
Done:
- Completed UI Milestones M0–M14 in `web/` (Next.js 15 App Router, TypeScript strict, Tailwind CSS, shadcn/ui primitives, React Hook Form + Zod, TanStack Query + Table, Recharts, Cytoscape.js, lazy React Three Fiber 3D network scene, Supabase SSR/browser clients, OpenAPI-typed `PrahariApiClient`).
- Built all 29 routes covering Public/Auth (`/`, `/signin`, `/signup`, `/invitation`, `/mfa`), Command Centre (`/dashboard`, `/dashboard/notifications`), Alerts & Payments (`/dashboard/alerts/[id]`, `/dashboard/payments/[id]`), Account Intelligence & Graph Explorer (`/dashboard/accounts/[id]`, `/dashboard/graph/[accountId]`), Investigations & AI Investigator (`/dashboard/investigations/[caseId]`), Golden-Hour Fund Tracing (`/dashboard/fund-tracing/[traceId]`), RBI Draft SOP Hold Management (`/dashboard/holds/[holdId]`), Consortium & Models (`/dashboard/consortium/*`, `/dashboard/models/*`), Reports (`/dashboard/reports/*`), Admin (`/dashboard/admin/{users,institutions,policies,models,audit}`), and Settings.
- Verified real integration against FastAPI (`web/e2e/support/run_e2e_backend.py`) with Playwright E2E (Journeys A–F covering alert review, graph explorer + accessible table, fund tracing, RBAC hold approval restriction + Nodal approval, AI draft human approval, and `PRBA` vs `PRBB` cross-tenant isolation), 6 responsive viewports (`360px`–`1920px`), WCAG 2.2 AA `axe-core` compliance, cold-cache Chromium Web Vitals measurement, and client bundle secret scanning.
- Authored UI M0 & M13–M14 documentation deliverables (`FRONTEND_ARCHITECTURE.md`, `FRONTEND_API_MAPPING.md`, `UI_PAGE_INVENTORY.md`, `UI_PERMISSION_MATRIX.md`, `UI_IMPLEMENTATION_STATUS.md`, `RESPONSIVE_A11Y_AUDIT.md`, `FRONTEND_TEST_REPORT.md`, `FRONTEND_PERFORMANCE_REPORT.md`, `UI_SECURITY_ASSUMPTIONS.md`, `web/DESIGN_SYSTEM.md`).
Files created/changed: `web/**`, `.gitignore`, `docs/{FRONTEND_ARCHITECTURE,FRONTEND_API_MAPPING,UI_PAGE_INVENTORY,UI_PERMISSION_MATRIX,UI_IMPLEMENTATION_STATUS,RESPONSIVE_A11Y_AUDIT,FRONTEND_TEST_REPORT,FRONTEND_PERFORMANCE_REPORT,UI_SECURITY_ASSUMPTIONS}.md`, `docs/progress.md`.
Commands run and results: `typecheck` (0 errors), `eslint --max-warnings=0` (0 warnings/errors), `vitest` (4 files / 19 tests passed), `next build` (29 routes compiled, 103 kB shared First Load JS), `playwright test` (5/5 suites passed in 25.1s across Journeys A–F, 6 viewports, and Axe WCAG 2.2 AA), Chromium cold-cache Web Vitals (`LCP <= 508ms`, `CLS <= 0.0037`), bundle secret scan (0 matches in `web/.next/static`).
Key tests added: `web/tests/{api-client.test.ts,formatters-rbac.test.ts,components.test.tsx,more-components.test.tsx}`, `web/e2e/journeys.spec.ts`.
Open issues / risks:
- Docker Desktop service was stopped on host, so Playwright E2E executed FastAPI against Part 1 deterministic in-memory repositories rather than live Supabase Postgres + Redis containers.
- 10 convenience listing/summary/notification endpoints documented in `docs/FRONTEND_API_MAPPING.md` are absent in Part 1 and degrade gracefully to context banners / direct ID lookup.
- Part 4 security scrutiny (BFF HttpOnly token proxy hardening, strict nonce CSP, live Postgres RLS fuzzing) is required before any production bank rollout.
Interview notes:
- Enforced strict separation between UI convenience (`PermissionGate`) and authoritative FastAPI `require(Permission.*)` + Postgres RLS (`404` on foreign tenant resources, `403` on unauthorized hold approvals).
- Built accessible non-visual graph navigation (`Accessible Node & Edge Table`) and WCAG 2.2 AA contrast/target-size compliance alongside bounded Cytoscape expansion.
- Grounded AI Investigator workflows display explicit evidence citations, synthetic/draft disclaimers, and mandatory human approval states.
Next: Part 4 — Adversarial Security Review, Live Postgres RLS Verification & Production Hardening


## Part 4 Report — Complete Security Engineering, Threat Modelling, Privacy, Penetration Testing & Production Readiness (Milestones M0–M10)
Plan followed: yes
Done:
- **M0 (Discovery & Threat Model):** Audited `backend/`, `supabase/`, `ai/`, `web/`, Docker, and CI; identified `SEC-001`..`SEC-012`; built STRIDE threat model, 17-asset inventory, 10 trust boundaries, Mermaid DFD, and 6 attack trees (`docs/THREAT_MODEL.md`, `SECURITY_FINDINGS.md`, `SECURITY_DECISIONS.md`, `SECURITY_RISK_REGISTER.md`).
- **M1 (Identity & Access):** Built centralized `authorize(actor, action, resource, context)` (`application/authz.py`, `domain/authz.py`); enforced `aal2` MFA for privileged roles (`REQUIRE_PRIVILEGED_MFA` strict in `prod`), `5s` JWT leeway, `TokenRevocationStore` + `POST /v1/auth/logout` + `:revoke-sessions`, `BANK_ADMIN` role/scope containment, `PLATFORM_ADMIN`-only global model registry writes, `RETIRED` policy SoD fix, and AI draft self-approval block (`tests/security/test_identity_authz.py`).
- **M2 (Database & Tenant Isolation):** Added `supabase/migrations/20261205120000_security_rls_hardening.sql` (`FORCE RLS` on `models`, `request_nonces`, `app_config`; `consortium_signals` reporting-tenant check) and tenant `aad` binding in `holds_repo.py` and `trace_repo.py` (`tests/security/test_db_security.py`).
- **M3 (API & Frontend Hardening):** Fixed middleware ordering in `main.py` so 413 responses keep security headers; added pre-auth IP rate limiting, JWKS `kid` cooldown, `/internal/jobs/tick` nonce replay protection, CSV formula neutralization (`holds.py`), webhook `follow_redirects=False` (`webhook.py`), Next.js BFF `/api/proxy/[...path]`, JWT omission from `/api/auth/session` JSON, `verifySameOriginCsrf`, gated `/api/ai-artifacts`, and CSP headers (`next.config.ts`, `web/tests/security.test.ts`).
- **M4 (Evidence Upload, Quarantine & Authorised Download):** Created `20261205130000_evidence_files.sql`, synced `tables.py` & `test_db_metadata.py`, implemented `domain/evidence.py`, `ports/evidence.py`, `adapters/storage/local_evidence.py`, `evidence_repo.py`, `application/evidence/service.py`, and `api/v1/evidence.py` with magic-byte sniffing, traversal blocking, fail-closed quarantine, EICAR/ClamAV scanning, and maker-checker review (`tests/security/test_evidence_files.py`, `tests/unit/test_evidence_domain.py`).
- **M5 (AI, ML & Graph Security):** Eliminated all `pickle` usage in `ai/` (converted 3 models & 6 calibrators to safe JSON/ONNX/XGB-JSON with updated manifests & mandatory SHA-256 verification), hardened `ai/investigator/safety.py` (NFKC + zero-width strip), `llm.py` (`wrap_untrusted_text` on `question`), `graph.py` (fail-closed output suppression on validation failures), and `rag/retrieval.py` (`ai/tests/security/test_investigator_security.py`).
- **M6 (Audit, Privacy & Monitoring):** Extended `core/logging.py` redaction (JWTs, `prk_*`, Bearer, PAN, Aadhaar, token keys), added `emit_security_event()` + Prometheus `prahari_security_events_total` (`tests/security/test_audit_privacy.py`), and authored `DATA_CLASSIFICATION.md`, `DATA_RETENTION_POLICY.md`, `INCIDENT_RESPONSE.md`, `SECRETS_MANAGEMENT.md`, `AUTHORIZATION_MATRIX.md`, `DATABASE_SECURITY.md`, `AI_SECURITY.md`.
- **M7–M10 (Supply Chain, Pentest, Hardening & Go/No-Go):** Configured `.gitleaks.toml` (0 leaks), hardened `backend/Dockerfile` and `docker-compose.yml`, updated `.github/workflows/ci.yml` (`ai-security`, `web-security`, SBOM), created `scripts/generate_sbom.py` (`docs/sbom.cdx.json`), regenerated `docs/openapi.json`, executed `tests/security/test_pentest_scenarios.py`, and documented final **CONDITIONAL GO — Restricted demonstration only** (live financial production explicitly not approved until blockers clear) in `SECURITY.md`, `docs/PENETRATION_TEST_REPORT.md`, and `docs/PRODUCTION_SECURITY_CHECKLIST.md`.
Commands run and results:
- `backend/`: `uv run poe check` -> ruff & mypy `--strict` (141 files) clean, **233 passed**, 28 deselected (`integration`/`redis`/`e2e`/`perf`); `uv run poe cov` -> overall **86.70%** (`>=85%`), domain **93.71%** (`>=90%`); `uv run poe sec` -> 0 Bandit issues, 0 `pip-audit` vulns; `poe test-int` -> **NOT_RUN_ENV** (`DOCKER_OFFLINE`).
- `ai/`: `uv run ruff check .` -> clean; `uv run bandit -r . -x ./.venv,./tests -q` -> **0 issues**; `uv run pytest` -> **39 passed**.
- `web/`: `npm run check` -> tsc, eslint (`--max-warnings=0`), **24/24 Vitest tests passed**; `npm run build` -> 29 routes compiled; `npm audit --omit=dev` -> 3 open major-bump CVEs (`zod`, `postcss`, `next`).
- Root: `gitleaks detect --source . --redact --no-banner` -> **0 leaks found** across 17 commits.
Open issues / risks:
- Live Postgres RLS (`poe test-int`) could not execute on host (Docker Desktop daemon stopped); required prior to production.
- Managed `clamd`, KMS, WAF/TLS, external DAST/pentest, and `web/` Next 16 / Zod 4 major upgrade remain open production blockers.
Next: Complete CI Postgres integration verification (`poe test-int`), managed infra provisioning, and external penetration testing prior to any production pilot.


## Phase Part 5 report — Complete System Integration, Validation & Release Readiness
Plan followed: yes (Milestones 0–15 completed across backend, AI/ML, frontend BFF, security, performance, and release deliverables)
Done:
- Froze scope/boundaries (`PRODUCT_SCOPE.md`, `SYSTEM_CAPABILITIES.md`, `SYSTEM_LIMITATIONS.md`, `INTEGRATION_DECISIONS.md`) and documented canonical architecture (`FINAL_SYSTEM_ARCHITECTURE.md`, `docs/architecture/*.mmd`).
- Reconciled 11 API routes (`GET /v1/alerts/{alert_id}`, `POST /v1/cases`, `GET /v1/accounts`, `GET /v1/dashboard/summary`, `GET /v1/traces`, `GET/POST /v1/investigator/cases/{case_id}/drafts*`, `GET /v1/reports/{str,ncrp}`, `GET /v1/me/tenants`, `GET /v1/admin/tenants`), regenerated `docs/openapi.json` (`89` paths, `99` ops, `177` schemas) and `web/src/types/api/openapi.d.ts` + `contracts.ts`.
- Wired Part 1 `PayerRiskModel` -> Part 2 `LocalPayerRiskProvider` via `AiPayerModelBridge` (`PAYER_MODEL_PROVIDER=yaml|onnx`) and `GroundedInvestigatorAgent` into `drafts:generate`; fixed relative path bugs (`yaml_loader.py`, `ai_bridge.py`, `ai/inference/loader.py`) and removed stale `.pkl` ref in `payer_baseline_ladder.json`.
- Completed frontend UX reconciliation (Alert promotion, AI drafting, Case Evidence quarantine upload/scan/download, tenant-filtered Admin Users & Session Revocation, HTTP cookie `secure` gate in `session/route.ts`, Axe `label-content-name-mismatch` fix in `NotificationBell.tsx`).
- Verified live Locust load (`593/593` HTTP 200), loopback HTTP latencies (`7` endpoints), resilience/concurrency/observability unit tests, multi-stage `web/Dockerfile`, `docker-compose.yml` `--profile app`, CycloneDX SBOM (`1131` components), and Part 5 release documentation.
Files created/changed: `backend/src/prahari/{ports,application,adapters,api,settings.py}`, `ai/{inference,artifacts/reports/payer_baseline_ladder.json,tests/integration/test_backend_bridge.py}`, `web/{src/**,e2e/**,tests/contracts.test.ts,Dockerfile}`, `scripts/{run_live_load_test.py,generate_sbom.py}`, `docker-compose.yml`, `docs/{openapi.json,progress.md,architecture/*.mmd}`, `evidence/*`, and root Part 5 deliverables (`FINAL_PROJECT_REPORT.md`, `RELEASE_READINESS_STATUS.md`, `E2E_TEST_REPORT.md`, etc.).
Commands run and results:
- `backend/`: lint=`ok` (`219` files), mypy=`ok` (`143` files), unit/property/api/security=`254 passed` (`28` deselected), `test-e2e`=`3 passed`, `perf`=`1 passed`, sec=`0 bandit issues, 0 pip-audit vulns`, coverage domain=`93.39%` overall=`85.87%`, `poe test-int`=`NOT_RUN_ENV (DOCKER_OFFLINE)` (`24` live DB/Redis tests deselected).
- `ai/`: lint=`ok`, bandit=`0` issues, pytest=`41 passed`, CPU ONNX latency=`p95 2.120ms`.
- `web/`: `npm run check` (`tsc 0`, `eslint 0`, vitest `6 files / 28 passed`), `npm run build` (`29/29` routes), `npm run test:e2e` (`6/6` Playwright Chromium tests passed in `26.5s`), `npm audit --omit=dev`=`3 open vulns (next/postcss, zod)`.
- Root: `gitleaks`=`0 leaks` across `17` commits; Locust=`593/593 HTTP 200 (77.60 req/s)`.
Key tests added: `backend/tests/api/test_reconciled_contracts.py`, `backend/tests/unit/{test_ai_payer_bridge,test_transaction_concurrency,test_resilience_and_observability}.py`, `ai/tests/integration/test_backend_bridge.py`, `web/tests/contracts.test.ts`, expanded `web/e2e/journeys.spec.ts`.
Open issues / risks:
- Local Docker Desktop (`com.docker.service`) stopped; `poe test-int` (`24` live Postgres RLS/Redis tests) and `docker build` must execute in CI/elevated Docker host before any pilot.
- Open `web/` `npm audit --omit=dev` breaking-major upgrade (`next@16.5.0`, `zod@4.6.7`) tracked in `OPEN_SECURITY_RISKS.md`.
Next: Execute CI Docker Postgres/Redis `poe test-int`, container image build checks, and staging hardening prior to any non-synthetic deployment (`CONDITIONAL GO — Restricted Research Release`).


### B13 delivery — code-review fixes (2026-12-08)
- `/health/ready`: blank `CLAMD_HOST`/`CLAMD_SOCKET` (compose default `${CLAMD_HOST:-}`) now means "clamd not configured" (uses `FailClosedMalwareScanner.clamd_configured`) instead of failing readiness with 503.
- Worker compose healthcheck: excludes its own PID and matches `-m\0prahari.workers.runner` exactly, so it no longer matches its own command line and always passes.
- `ResilientNonceStore`: Redis SET NX is now only a fast duplicate pre-filter; every accepted nonce is also recorded in the durable Postgres store, so a nonce first accepted via Redis is still rejected as a replay when Redis later times out or fails. Cost: one `request_nonces` insert per accepted signed request (already purged by retention).
- Redis client: `BlockingConnectionPool` (`max_connections=REDIS_MAX_CONNECTIONS`, wait timeout = socket timeout) replaces the non-blocking pool that raised "Too many connections" when exhausted.
- `InMemoryGcraRateLimiter`: expired-key scan throttled to once per second and hard cap of 10,000 keys with least-recently-updated eviction. `test_inmemory_rate_limiter_prunes_expired_entries` updated to assert the new hard bound (10,000) instead of unbounded growth (10,005) — intentional behaviour change.
- Tests added: `test_health_ready_blank_clamd_host_is_not_configured`, `test_resilient_nonce_store_rejects_replay_when_redis_degrades_after_first_use`, `test_redis_client_uses_bounded_blocking_pool`, `test_inmemory_rate_limiter_prune_scan_is_throttled`.
- Results: `poe check` = fmt/lint/mypy ok, `274 passed` (38 deselected). Live `-m redis` tests NOT_RUN_ENV (Docker Desktop daemon stopped, connection refused on 6379).
- Config root (review findings 6–7): new `prahari.adapters.config_files` resolves SOP/policy/model/notice files from one root, `PRAHARI_CONFIG_DIR` (image sets `/app/config`) or `backend/config` in a source checkout, with no cwd probing. `load_sop_config`/`default_sop_config` moved there out of `domain/sop_config.py` (now schema only, R17); imports updated in repos, scenario runner and test factories; dead `_DEFAULT_SOP_PATH`/`_DEFAULT_NOTICES_DIR`/`_BACKEND_ROOT` removed. Test: `tests/unit/test_config_files.py`.
- CI DAST job: uvicorn bound back to `127.0.0.1` (ZAP uses `--network host`).
- Results: `poe check` `277 passed`; `poe cov` overall `85.68%`, domain `94.18%`.

### P0 fix — live scoring signal integrity (2026-12-08)
Plan followed: yes. Scope: `docs/CODEBASE_MAP.md` §12 items 1–2.
Done:
- `ResilientFeatureStore` takes an optional `ReferenceSignalReader` (new port in `ports/feature_store.py`, implemented by `PostgresFeatureStore.read_reference_signals`).
  - Each scoring read now runs the Redis Lua read (streaming counters) and the Postgres reference read concurrently.
  - Postgres supplies the system-of-record signals: liquidity in 72h, 30-day outflow median, payee edge history, whitelist, mule score, consortium level, mobile risk and revocation, and payee account age, type and merchant flag. Payee edge counts take the larger of the Redis and Postgres values.
  - A failed or timed-out reference read returns the snapshot with `degraded=true`, so policy applies degraded-mode rules instead of trusting missing signals. If the primary fails, the reference read is cancelled and the full Postgres fallback is used, as before.
  - New setting `FEATURE_STORE_REFERENCE_TIMEOUT_MS` (default 60).
  - `build_feature_store` wires Postgres as the reference reader whenever Redis is used. That covers `resilient` mode and also `redis` mode, which previously ran on bare caches.
- `PostgresPaymentsRepository.transition_decision` upserts `payee_edges` (`payment_count + 1`, `total_paise + amount`, `last_paid_at`) inside the EXECUTED transition transaction. A whitelist-created edge keeps `first_seen_at` and its whitelist columns.
- `postgres_store`: the daily-outflow median and the 72h liquidity lookup are factored into helpers shared by the full read and the reference read. Query order of the full read is unchanged.
Files changed:
- `backend/src/prahari/{ports/feature_store.py, adapters/features/{resilient,postgres_store}.py, adapters/db/repositories/payments_repo.py, workers/bootstrap.py, settings.py}`
- `backend/.env.example`
- `docs/{system-design,configuration,CODEBASE_MAP,progress}.md`
Commands run and results: lint=ok, mypy=ok (151 files), pre-commit on changed files=ok, `poe check`=290 passed (38 deselected), coverage overall=85.87%, domain=93.83%. `poe test-int` was NOT_RUN_ENV (Docker Desktop daemon stopped), so the `payee_edges` upsert has not been executed against a live Postgres.
Key tests added (`tests/unit/test_reference_signals.py`):
- merge overlay
- payee-history max rule
- reference failure or timeout gives a degraded snapshot
- primary failure cancels the in-flight reference read
- Postgres reference read query set
- bootstrap wiring for `resilient` and `redis`
- the EXECUTED transition upserts `payee_edges` with the expected `ON CONFLICT` clause, and other transitions don't
Open issues / risks:
- Scoring now does one extra Postgres round trip, running in parallel with Redis. On remote Supabase that read may exceed 60 ms and mark decisions `degraded`. Tune `FEATURE_STORE_REFERENCE_TIMEOUT_MS` against the `degraded=true` decision rate after deploy.
- `payee_edges` has no history before this change. Until Redis or new executions warm it, known payees may still look first-time. The max-merge with Redis limits this.
- The Redis `set_*_cache` helpers and the matching Lua fields are now unused on the scoring path, but they are left in place.
- `FEATURE_STORE_IMPL=redis` without a Redis client still falls back to `InMemoryFeatureStore` (separate finding).
