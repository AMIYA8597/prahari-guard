# PRAHARI Quickstart Guide (Windows 11 PowerShell)

Follow these steps to run PRAHARI locally as a single integrated research/simulation platform.

---

## 1. Install Dependencies

```powershell
# Backend (Python 3.12 + uv)
Set-Location backend
uv sync --all-extras

# AI/ML Workspace (Python 3.12 + uv)
Set-Location ..\ai
uv sync --all-extras

# Frontend (Node 20/22 + npm)
Set-Location ..\web
npm ci
```

---

## 2. Fast Self-Contained Integrated Demo (No Docker Required)

Run the full-stack Playwright E2E harness (starts in-memory FastAPI on `:8010` + Next.js 15 on `:3010` and runs Journeys A–G):

```powershell
Set-Location web
npm run test:e2e
```

---

## 3. Full Local Stack with Supabase Postgres & Redis (Requires Docker Desktop Running)

```powershell
# 1. Start Redis cache
docker compose up -d redis

# 2. Start Supabase Postgres & apply 16 migrations + synthetic seed
uv --directory backend run poe db-start
uv --directory backend run poe db-reset

# 3. Copy env templates & generate local crypto keys (never commit .env!)
Copy-Item backend\.env.example backend\.env
Copy-Item web\.env.example web\.env.local
uv --directory backend run python scripts\gen_keys.py

# 4. Run FastAPI backend (:8000) & Next.js frontend (:3000)
uv --directory backend run poe dev
# In a second PowerShell window:
Set-Location web; npm run dev
```

See [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md) and [DEMO_ENVIRONMENT.md](DEMO_ENVIRONMENT.md) for containerized `--profile app` execution and synthetic credentials.
