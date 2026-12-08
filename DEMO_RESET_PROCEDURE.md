# PRAHARI Demo Reset Procedure

Because all demo tenants, audit logs, and test databases use synthetic fixtures (`supabase/seed.sql` and in-memory test factories), resetting the demo environment is deterministic and fast.

---

## 1. Local Full-Stack Database Reset (Requires Docker Desktop)

> **Warning (`AGENTS.md` R29)**: NEVER run `db reset`, `DROP`, or mass `DELETE` against a linked remote Supabase project. Use `db reset` strictly on local Docker Supabase.

```powershell
# Reset local Supabase schema (replays all 16 SQL migrations + synthetic seed.sql)
uv --directory backend run poe db-reset

# Restart Redis cleanly (ephemeral store: --save "" --appendonly no in docker-compose.yml)
docker compose restart redis
```

---

## 2. Playwright / Self-Contained E2E Reset

`web/e2e/support/run_e2e_backend.py` launches an isolated ephemeral FastAPI server backed by fresh deterministic in-memory state (`PRBA` / `PRBB` synthetic tenants, cases, holds, traces, accounts, evidence quarantine directory inside OS temp). Every `npm run test:e2e` run starts cleanly with zero residual filesystem or database state.

---

## 3. Temporary Files & Evidence Quarantine Cleanup

- E2E temporary evidence directories live under system temp / Playwright teardown (`try/finally` cleanup).
- Local `backend/var/evidence_store/` test uploads can be wiped between manual local dev demos while preserving container directory permissions (`quarantine/`, `approved/`).
