# PRAHARI Recovery Procedures

This document complements the domain runbooks under `docs/runbooks/` (`deploy.md`, `incident.md`, `restore.md`, `rotate-keys.md`) with cross-stack integration recovery procedures verified during Part 5 testing.

---

## 1. Online Feature Store (Redis) Degradation & Recovery

1. **Automated Behavior**: When Redis exceeds `25 ms` or refuses connections inside `ResilientFeatureStore`, `read_scoring_features` increments `prahari_feature_store_errors_total{impl="primary"}`, emits `feature_store_primary_failed`, falls back to Postgres features (or degraded defaults with `"degraded": true`), and continues scoring payments without downtime.
2. **Recovery Steps**:
   - Check Redis container health (`docker compose ps` / `redis-cli ping`).
   - Restore or restart local Redis (`docker compose up -d redis`).
   - Verify `/health/ready` reports `"components": {"db": "ok", "redis": "ok"}`.
   - Confirm `prahari_degraded_decisions_total` stabilizes cleanly.

---

## 2. AI/ML ONNX Model Load Failure Recovery

1. **Automated Behavior**: If `PAYER_MODEL_PROVIDER=onnx` and the ONNX manifest (`AI_MANIFEST_PATH`) or `.onnx` binary is missing/unreadable, `AiPayerModelBridge` fails closed to YAML `BaselinePayerModel` (`baseline_payer_v1.yaml`), preventing payment-scoring outages.
2. **Recovery Steps**:
   - Check `AI_MANIFEST_PATH` env variable and inspect `ai/artifacts/manifests/payer-lgbm-v1.manifest.json`.
   - Verify SHA-256 checksums of ONNX artifacts via `uv run python -m ai.scripts.evaluate_all`.
   - Restart backend API workers or temporarily toggle `PAYER_MODEL_PROVIDER=yaml` until verified artifacts are restored.

---

## 3. PostgreSQL / Supabase Readiness Loss

1. **Symptoms**: `GET /health/ready` returns `503 Service Unavailable` with `Database readiness check failed` or `Schema prahari migrations not applied`.
2. **Recovery Steps**:
   - Verify Supabase Postgres service and `DATABASE_URL` connectivity.
   - Check applied SQL migrations against `supabase/migrations/` (16 ordered migrations).
   - Never run destructive `db reset` against remote Supabase; use `docs/runbooks/restore.md` for PITR/backup restoration procedures.

---

## 4. JWT / API Signing Key Compromise or Revocation

1. **Human Sessions**: Invoke `POST /v1/admin/users/{user_id}:revoke-sessions` (`ADMIN_SESSIONS_REVOKE`) or call `Revoke Sessions` from `/dashboard/admin/users` to revoke active tokens cleanly (`revoked_tokens` table / BFF cookie clear).
2. **API Clients / Keys**: Revoke compromised `api_clients` and follow `docs/runbooks/rotate-keys.md` for versioned `PII_ENCRYPTION_KEYS`, `CONSORTIUM_HMAC_KEYS`, `SUPABASE_JWT_SECRET`, and `METRICS_TOKEN` rotation.

---

## 5. Background Job Dead-Letter Inspection

1. **Detection**: Monitor `prahari_jobs_total{status="DEAD"}` and `prahari_job_lag_seconds`.
2. **Recovery**: Inspect dead-lettered job payloads/errors in `job_queue`, resolve downstream target issue (notice sink or webhook consumer), and enqueue a clean compensating job rather than mutating append-only `audit_log` or event tables.
