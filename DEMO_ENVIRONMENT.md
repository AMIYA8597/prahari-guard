# PRAHARI Demo Environment Guide

- **Classification**: Strictly **SYNTHETIC / SIMULATED RESEARCH ENVIRONMENT**.
- **Boundaries**: No real UPI switch connectivity, no real bank customer PII, no real account freezing, and no external interbank messaging occur in any demo flow.

---

## 1. Synthetic Participant Tenants (`supabase/seed.sql` & E2E Harness)

| Tenant UUID | Code | Kind | Name | Bank Code | Demo Flag |
| --- | --- | --- | --- | --- | --- |
| `01930000-0000-7000-8000-000000000001` | `PLATFORM` | `PLATFORM` | Prahari Platform Operator | `null` | `true` |
| `01930000-0000-7000-8000-000000000002` | `PRHUB` | `CONSORTIUM_HUB` | Prahari Consortium Hub | `null` | `true` |
| `01930000-0000-7000-8000-000000000011` | `PRBA` | `BANK` | Pragati Rashtriya Bank (Synthetic) | `PRBA` | `true` |
| `01930000-0000-7000-8000-000000000012` | `PRBB` | `BANK` | Prabhat Bharatiya Bank (Synthetic) | `PRBB` | `true` |
| `01930000-0000-7000-8000-000000000013` | `PRBC` | `BANK` | Pravah Cooperative Bank (Synthetic) | `PRBC` | `true` |

---

## 2. Launching the Integrated Demo Stack

### Option A: Automated Playwright E2E Self-Contained Stack
Runs the deterministic in-memory FastAPI E2E backend (`web/e2e/support/run_e2e_backend.py`) on `http://127.0.0.1:8010` and Next.js 15 frontend on `http://127.0.0.1:3010` (does not require Docker/Postgres):
```powershell
Set-Location web
npm run test:e2e
```

### Option B: Full Local Database Stack (Requires Docker Desktop Running)
```powershell
docker compose up -d redis
uv --directory backend run poe db-start
uv --directory backend run poe db-reset
uv --directory backend run poe dev   # http://127.0.0.1:8000
```
And in a separate terminal:
```powershell
Set-Location web
npm run dev                          # http://127.0.0.1:3000
```

---

## 3. Security Guardrail: Production Mode Unmount

When `ENV=prod`, FastAPI automatically unmounts `/v1/dev/*` scenario execution routes (verified returning `HTTP 404` in `backend/tests/api/test_dev_scenarios.py::test_dev_scenarios_route_and_prod_unmount`).
