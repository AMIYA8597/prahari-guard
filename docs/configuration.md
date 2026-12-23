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
| `IDEMPOTENCY_IN_PROGRESS_LEASE_SECONDS` | How long an `IN_PROGRESS` idempotency key blocks retries before a crashed request's key can be reclaimed (5–3600). A handler that raises releases its key immediately | `120` | all |
| `WEBHOOK_ENDPOINTS_JSON` | Secret. Bank webhook endpoints, JSON list of `{"tenant_id","tenant_code","url","secret_hex"}` (secret ≥ 32 bytes). Validated at worker start; the destination and signing key never come from job payloads. Unset → deliveries are counted as `not_configured` in `prahari_webhook_deliveries_total` | `[{"tenant_id":"…","tenant_code":"PRBA","url":"https://…","secret_hex":"<64 hex>"}]` | optional |
| `RETENTION_JOBS_DAYS` | Worker purge: delete `jobs` rows that are `SUCCEEDED` or `DEAD` and older than this many days (1–3650) | `14` | worker |
| `RETENTION_OUTBOX_DAYS` | Worker purge: delete **published** `outbox` rows older than this (unpublished rows are never purged) (1–3650) | `7` | worker |
| `RETENTION_NONCE_HOURS` | Worker purge: delete request-signing nonces older than this; must exceed the signature timestamp window (1–720) | `24` | worker |
| `RETENTION_PURGE_BATCH` | Rows deleted per statement, so a purge never holds long locks (100–100000) | `5000` | worker |
| `RETENTION_PURGE_INTERVAL_SECONDS` | Minimum gap between purge runs; ticks in between skip it (60–86400). Expired revoked tokens and expired idempotency keys are purged in the same run | `3600` | worker |
| `PAYER_MODEL_PROVIDER` / `AI_MANIFEST_PATH` | `onnx` uses the Layer 2 model (needs the `ai` package, i.e. the `docker/backend-ai.Dockerfile` image). The model is loaded and sha256-verified at startup; with `ENV=prod` any failure (package/deps missing, manifest not `APPROVED`, checksum mismatch) **stops startup** instead of falling back to the YAML baseline | `onnx`, `/app/ai/artifacts/manifests/payer-lgbm-v1.manifest.json` | optional |
| `SCORE_BUDGET_MS` | Scoring time budget | `80` | all |
| `DECISION_PERSIST_MODE` | `sync` \| `async` | `sync` | all |
| `SUPABASE_URL` | Supabase project URL. With `ENV=prod`, `SUPABASE_URL`, `SUPABASE_JWKS_URL` and `SUPABASE_JWT_ISSUER` must be `https://` (startup fails otherwise); only a loopback host may stay `http://` | `http://127.0.0.1:54321` | all |
| `TRUSTED_PROXY_CIDRS` | Comma-separated proxy CIDRs whose `X-Forwarded-For`/`-Proto` headers are trusted. The default trusts loopback and every RFC 1918 range, so with `ENV=prod` it **must be set explicitly** to the real proxy addresses (startup fails otherwise); otherwise any peer on the private network could forge client IPs and HTTPS | `127.0.0.1/32,::1/128` | prod |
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
| `METRICS_TOKEN` | Bearer token for `/metrics`. **Required**; startup fails if it is shorter than 16 characters | `<random, >=16 chars>` | all |
| `RUN_INPROCESS_WORKER` | Run the queue worker inside the API process (single-container free tier). Default `false`: run `prahari worker` separately | `false` | all |
| `ENFORCE_HTTPS` | Reject non-HTTPS requests (after trusted-proxy `X-Forwarded-Proto` resolution) with 403 `https_required`; `/health/*` exempt. Unset = on in `prod`, off elsewhere; `false` is refused when `ENV=prod` | unset | all |
| `REQUIRE_PRIVILEGED_MFA` | Require `aal2` (MFA) JWTs for privileged roles. Unset = on in `prod`; `false` is refused when `ENV=prod` | unset | all |
| `KEY_PROVIDER` | Where crypto keys come from: `env` (the key variables above), `vault` or `kms`. `ENV=prod` refuses `env` unless `ALLOW_ENV_KEYS_IN_PROD=true` (break-glass only) | `env` | all |
| `VAULT_ADDR` / `VAULT_TOKEN` / `VAULT_KV_MOUNT` / `VAULT_KV_PATH` / `VAULT_NAMESPACE` | HashiCorp Vault KV source; `VAULT_ADDR` and `VAULT_TOKEN` are required when `KEY_PROVIDER=vault` | — / — / `secret` / `prahari/keys` / — | vault |
| `KMS_KEY_ID` / `KMS_WRAPPED_KEYS_JSON` | KMS-wrapped key bundle; both required when `KEY_PROVIDER=kms` | — | kms |
| `REDIS_MAX_CONNECTIONS` | Redis connection-pool size (2–500) | `50` | all |
| `RATE_LIMIT_PREAUTH_PER_SEC` | Per-IP limit applied before authentication (burst = 2×) | `60` | all |
| `RATE_LIMIT_FAIL_CLOSED` | When Redis is unavailable: `true` rejects requests, `false` falls back to the in-process limiter | `false` | all |
| `EVIDENCE_STORAGE_ROOT` | Directory for the quarantined evidence store | `var/evidence_store` | all |
| `CLAMD_HOST` / `CLAMD_PORT` / `CLAMD_SOCKET` | ClamAV daemon (TCP or Unix socket). Unset or blank = not configured: uploads stay `QUARANTINED` (fail closed) and readiness reports the scanner as absent | — / `3310` / — | all |
| `EVIDENCE_SCAN_TIMEOUT_SECONDS` | Per-file clamd scan timeout (0.2–120) | `15.0` | all |
| `WORKER_BATCH_SIZE` / `WORKER_POLL_INTERVAL_MS` | Worker tuning | `20` / `1000` | all |
| `RATE_LIMIT_SCORE_PER_SEC` / `RATE_LIMIT_DEFAULT_PER_SEC` | Rate limits | `200` / `20` | all |
| `MAX_BODY_BYTES` / `MAX_BATCH_BODY_BYTES` | Body limits | `1048576` / `5242880` | all |
| `SOP_CONFIG_PATH` | SOP YAML | `config/sop/rbi_draft_2026_09_11.yaml` | all |
| `POLICY_DEFAULT_PATH` | Default policy YAML | `config/policy/default_v1.yaml` | all |
| `DEMO_ALLOW_CLOCK_OFFSET` | Allow per-tenant clock offset (never in prod) | `true` in dev/demo | dev, demo |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | Optional tracing export | — | optional |
| `PRAHARI_API_DB_PASSWORD` / `PRAHARI_WORKER_DB_PASSWORD` | Used only by `set_db_role_passwords.py` | `<random>` | scripts |
| `LOCAL_SUPABASE_SERVICE_ROLE_KEY` | Used only by local dev scripts to create Auth users; never read by the API | from `supabase status` | scripts (local) |
