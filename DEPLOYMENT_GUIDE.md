# PRAHARI Deployment Guide

This guide documents reproducible local and containerized deployment of all PRAHARI subsystems.
**Note**: Container builds (`docker build`) and live Docker/Supabase startup are verified via configuration/YAML inspection while local Docker Desktop (`com.docker.service`) is stopped on this host (`NOT_RUN_ENV (DOCKER_OFFLINE)`).

---

## 1. Prerequisites & Tooling

- **Python**: 3.12 (`uv` package manager)
- **Node.js**: 20/22 LTS + `npm`
- **Database & Auth**: Supabase CLI + PostgreSQL 17 (matches `supabase/config.jsonc`; local via Docker Desktop or hosted Supabase project)
- **Cache / Online Features**: Redis 7 (`redis:7-alpine` in `docker-compose.yml` or hosted Upstash)

---

## 2. Environment Configuration (Zero Committed Secrets)

1. **Backend (`backend/.env`, copied from `backend/.env.example`)**:
   - Generate 32-byte base64 keys locally: `uv --directory backend run python scripts/gen_keys.py` (or keep placeholders replaced cleanly).
   - Required variables: `DATABASE_URL`, `WORKER_DATABASE_URL`, `REDIS_URL`, `SUPABASE_URL`, `SUPABASE_JWKS_URL` (or `SUPABASE_JWT_SECRET` for HS256 test/local verification), `PII_ENCRYPTION_KEYS`, `PII_ACTIVE_KID`, `BLIND_INDEX_KEY`, `CONSORTIUM_HMAC_KEYS`, `CONSORTIUM_ACTIVE_KID`, `API_KEY_PEPPER`, `CURSOR_SIGNING_KEY`, `TICK_SECRET`, `METRICS_TOKEN`.
   - Optional AI bridge toggle: `PAYER_MODEL_PROVIDER=yaml` (default) or `onnx` with `AI_MANIFEST_PATH=../ai/artifacts/manifests/payer-lgbm-v1.manifest.json`.
   - Security boundary: Never use `postgres` or `service_role` keys in API/BFF runtime; connect strictly via `prahari_api` / `prahari_worker`.

2. **Frontend (`web/.env.local`, based on `web/.env.example`)**:
   - `NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8000` (and `PRAHARI_API_URL` for BFF SSR/proxy if different in Docker networking)
   - `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY`
   - Feature flags (`NEXT_PUBLIC_FF_*`).

---

## 3. Database Schema & 21 Ordered Supabase Migrations

Configuration lives in `supabase/config.jsonc` (not `config.toml`). Migrations in `supabase/migrations/` are the single source of truth (never edit applied migrations):

1. `20261204151909_init_schema_roles_extensions.sql`
2. `20261204152123_identity.sql`
3. `20261204152130_customers_accounts.sql`
4. `20261204152135_transactions.sql`
5. `20261204152140_decisions_policies_models.sql`
6. `20261204152145_risk_consortium_mule.sql`
7. `20261204152150_alerts_cases.sql`
8. `20261204152155_holds_sop.sql`
9. `20261204152200_complaints_traces.sql`
10. `20261204152205_investigator_reporting.sql`
11. `20261204152210_system_tables.sql`
12. `20261204152215_rls_and_grants.sql`
13. `20261204152220_cron_schedules.sql`
14. `20261204153000_auth_lookup_functions.sql`
15. `20261205120000_security_rls_hardening.sql`
16. `20261205130000_evidence_files.sql`
17. `20261205140000_token_revocations.sql`
18. `20261212120000_worker_retention_purge.sql`
19. `20261212130000_case_notes_encrypted_body.sql`
20. `20261213090000_partition_rls_decision_immutability.sql`
21. `20261213120000_tenant_composite_foreign_keys.sql`

Apply locally (Docker running):
```powershell
uv --directory backend run poe db-start
uv --directory backend run poe db-reset
```
Apply to remote Supabase (non-destructive):
```powershell
supabase link --project-ref <ref>
supabase db push
```

---

## 4. Build, Start & Smoke Verification

### Local Development Mode
```powershell
docker compose up -d redis
uv --directory backend run poe dev    # http://127.0.0.1:8000
cd web; npm ci; npm run dev           # http://127.0.0.1:3000
```

### Containerized Stack (`docker-compose.yml` `--profile app`)
- `backend/Dockerfile`: Multi-stage non-root `prahari` user running Uvicorn (`--no-server-header`) on port `8000` with `/health/live` healthcheck and restricted `/app/var/evidence_store/{quarantine,approved}` permissions (`RUN_INPROCESS_WORKER=false` by default; `worker` service runs separately).
- `docker/backend-ai.Dockerfile`: Opt-in image bundling the `ai` package for ONNX payer scoring and the LangGraph investigator.
- `web/Dockerfile`: Multi-stage non-root `nextjs` user running Next.js 16 standalone server (`node server.js`) on port `3000`.
- Build & start:
```powershell
docker compose --profile app up --build -d
```

### Post-Deploy Smoke Checks
1. `GET /health/live` -> `HTTP 200 {"status": "ok"}`
2. `GET /health/ready` -> `HTTP 200 {"status": "ready", "components": {"db": "ok", "redis": "ok"}}`
3. Verify `ENV=prod` unmounts `/v1/dev/*` routes (`HTTP 404`).

---

## 5. Rollback Procedure

1. Revert API/Web container tags or Git commit and re-run `docker compose --profile app up -d` / platform deploy.
2. Never run `DROP` or destructive schema resets on remote production DB; apply additive compensating migrations (`supabase/migrations/`) and restore PITR backups per `docs/runbooks/restore.md` if required.
3. For model/policy regressions, roll back policy activation via maker-checker `POST /v1/admin/policies/{version}:activate` or toggle `PAYER_MODEL_PROVIDER=yaml`.
