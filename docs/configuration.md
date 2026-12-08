# Prahari Backend — Configuration & Environment Variable Catalogue (v1.0)

> Source: PRAHARI Layer 1 Backend Master Prompt Pack — APPENDIX 1.

# APPENDIX 1 — ENVIRONMENT VARIABLE CATALOGUE

Generate keys with: `uv run python backend/scripts/gen_keys.py` (prints 32-byte base64 values). Never commit real values.

| Variable | Purpose | Example / format | Required in |
| --- | --- | --- | --- |
| `ENV` | `dev` \| `test` \| `demo` \| `prod` | `dev` | all |
| `LOG_LEVEL` | Logging level | `INFO` | all |
| `PUBLIC_BASE_URL` | Externally reachable API URL | `http://127.0.0.1:8000` | all |
| `CORS_ALLOWED_ORIGINS` | Comma-separated origins (Layer 3) | `http://localhost:3000` | all |
| `DATABASE_URL` | API role connection | `postgresql+asyncpg://prahari_api:<pw>@127.0.0.1:54322/postgres` (remote: Supavisor session URL with user `prahari_api.<project_ref>`) | all |
| `WORKER_DATABASE_URL` | Worker role connection | same pattern with `prahari_worker` | all |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` | Pool sizing (free tier: small) | `5` / `5` | all |
| `DB_STATEMENT_CACHE_SIZE` | asyncpg cache; `0` for transaction pooling | `100` | all |
| `TEST_DATABASE_URL` | Superuser URL for tests (local only) | `postgresql+asyncpg://postgres:postgres@127.0.0.1:54322/postgres` | test |
| `REDIS_URL` | Online features, nonces, rate limits | `redis://127.0.0.1:6379/0` (remote `rediss://…`) | optional |
| `FEATURE_STORE_IMPL` | `memory` \| `redis` \| `postgres` \| `resilient` | `resilient` | all |
| `FEATURE_STORE_TIMEOUT_MS` | Redis call timeout | `25` | all |
| `FEATURE_STORE_REFERENCE_TIMEOUT_MS` | Budget for the concurrent Postgres reference-signal read (consortium, mobile risk, mule score, payee account, whitelist, liquidity, outflow median). On timeout the decision is marked `degraded` | `60` | all |
| `SCORE_BUDGET_MS` | Scoring time budget | `80` | all |
| `DECISION_PERSIST_MODE` | `sync` \| `async` | `sync` | all |
| `SUPABASE_URL` | Supabase project URL | `http://127.0.0.1:54321` | all |
| `SUPABASE_JWKS_URL` | JWKS endpoint | `${SUPABASE_URL}/auth/v1/.well-known/jwks.json` | all |
| `SUPABASE_JWT_ISSUER` | Expected `iss` | `${SUPABASE_URL}/auth/v1` | all |
| `SUPABASE_JWT_AUDIENCE` | Expected `aud` | `authenticated` | all |
| `SUPABASE_JWT_SECRET` | Legacy HS256 secret (only if the project uses it) | — | optional |
| `PII_ENCRYPTION_KEYS` | JSON map kid → base64 32-byte key | `{"k1":"<b64>"}` | all |
| `PII_ACTIVE_KID` | Key id for new encryptions | `k1` | all |
| `BLIND_INDEX_KEY` | Base64 32-byte HMAC key | `<b64>` | all |
| `CONSORTIUM_HMAC_KEYS` / `CONSORTIUM_ACTIVE_KID` | Hub keyed-hash keys | `{"c1":"<b64>"}` / `c1` | all |
| `API_KEY_PEPPER` | HMAC pepper for API keys | `<b64>` | all |
| `CURSOR_SIGNING_KEY` | Pagination cursor HMAC | `<b64>` | all |
| `TICK_SECRET` | Tick HMAC secret (also in Vault + GitHub Secrets) | `<b64>` | all |
| `METRICS_TOKEN` | Bearer token for `/metrics` | `<random>` | all |
| `RUN_INPROCESS_WORKER` | Run the queue worker inside the API | `true` | all |
| `WORKER_BATCH_SIZE` / `WORKER_POLL_INTERVAL_MS` | Worker tuning | `20` / `1000` | all |
| `RATE_LIMIT_SCORE_PER_SEC` / `RATE_LIMIT_DEFAULT_PER_SEC` | Rate limits | `200` / `20` | all |
| `MAX_BODY_BYTES` / `MAX_BATCH_BODY_BYTES` | Body limits | `1048576` / `5242880` | all |
| `SOP_CONFIG_PATH` | SOP YAML | `config/sop/rbi_draft_2026_09_11.yaml` | all |
| `POLICY_DEFAULT_PATH` | Default policy YAML | `config/policy/default_v1.yaml` | all |
| `DEMO_ALLOW_CLOCK_OFFSET` | Allow per-tenant clock offset (never in prod) | `true` in dev/demo | dev, demo |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | Optional tracing export | — | optional |
| `PRAHARI_API_DB_PASSWORD` / `PRAHARI_WORKER_DB_PASSWORD` | Used only by `set_db_role_passwords.py` | `<random>` | scripts |
| `LOCAL_SUPABASE_SERVICE_ROLE_KEY` | Used only by local dev scripts to create Auth users; never read by the API | from `supabase status` | scripts (local) |
