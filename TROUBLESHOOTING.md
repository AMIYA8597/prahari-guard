# PRAHARI Troubleshooting Guide

| Symptom | Likely Cause | Diagnostic Check | Fix |
| --- | --- | --- | --- |
| `GET /health/ready` returns `503` (`Database readiness check failed`) | Supabase Postgres stopped or wrong `DATABASE_URL` | `supabase status` or `docker ps` | Start Docker Desktop & run `supabase start` / fix `DATABASE_URL` |
| `POST /v1/payments/score` returns `422` (`InvalidIdentifierError: Account identifier must be 'IFSC:account_number'`) | Caller sent `payer.account_ref` without `<IFSC>:<account_number>` separator | Inspect `errors` array in `application/problem+json` response | Format `payer.account_ref` as `PRBA0000001:100000001` |
| `POST /v1/payments/score` returns `404` (`Payer account or customer not found`) | Account `blind.digest(ACCOUNT, ...)` not seeded in `customer_accounts` | Query seeded customer external refs & blind index key alignment | Re-seed synthetic tenant accounts with active `BLIND_INDEX_KEY` |
| `POST /v1/payments/score` returns `"degraded": true` | Redis offline or feature fetch exceeded 25 ms budget | Check `/health/ready` Redis status & `prahari_feature_store_errors_total` | Restore Redis (`docker compose up -d redis`) and verify `REDIS_URL` |
| `POST /v1/investigator/cases/{case_id}/drafts:generate` shows fallback template without LLM/ONNX details | `PAYER_MODEL_PROVIDER` or `ai/` RAG/LangGraph dependencies unavailable or `ai/` not on path | Inspect response `model_name` & backend startup logs | Ensure Python runs with repo root `ai/` package installed (`uv sync`) |
| Browser loses auth session immediately on `http://localhost:3010` reload | Secure cookie attribute set over plain HTTP or backend JWT clock skew (`nbf`/`exp`) | Inspect Set-Cookie flags on `/api/auth/session` response | Keep `NODE_ENV=development` or HTTPS behind TLS proxy; keep backend `clock` synced |
| `GET /metrics` returns `401 Unauthorized` | Missing or mismatched `Authorization: Bearer <METRICS_TOKEN>` header | Verify `.env` `METRICS_TOKEN` matches Prometheus scraper secret | Pass exact `METRICS_TOKEN` bearer token |
| Frontend BFF `/api/proxy/*` returns `502` | Backend FastAPI not reachable on `PRAHARI_API_URL` / `NEXT_PUBLIC_API_BASE_URL` | Check backend `/health/live` on port `8000` | Start FastAPI (`uv run poe dev`) and confirm BFF target URL |
