# Runbook: Deploy & Free-Tier Hosting

## Local Stack (Windows 11 PowerShell)

1. Start Redis (`redis:7-alpine`): `docker compose up -d redis`
2. Start Supabase Postgres & apply migrations + synthetic seed:
   ```powershell
   uv --directory backend run poe db-start
   uv --directory backend run poe db-reset
   ```
3. Generate non-secret keys (`backend\scripts\gen_keys.py`) and populate `backend\.env` (never commit `.env`).
4. Start API + in-process worker: `uv --directory backend run poe dev`

## Remote Hosting (Render / Hugging Face Spaces + Supabase Mumbai + Upstash)

- **Database:** Supabase Free Project in `ap-south-1` (Mumbai). Connect via **Supavisor session pooler** (or transaction pooler with `DB_STATEMENT_CACHE_SIZE=0`) using the least-privilege role `prahari_api.<project_ref>` — never `postgres` or `service_role`.
- **Migrations:** Run `supabase link --project-ref <ref>` and `supabase db push` (never `db reset` on remote).
- **Scheduler:** Store `TICK_SECRET` in Supabase Vault (`prahari_tick_secret`), set `prahari.app_config('tick')` to your HTTPS `/internal/jobs/tick` URL, and set GitHub Actions secrets `PRAHARI_TICK_URL` + `TICK_SECRET` for backup cron (`.github/workflows/ticker.yml` & `.github/workflows/keepalive.yml`).
- **Smoke check:** `GET /health/ready` returns `200`, `ENV=prod` unmounts `/v1/dev/*` (`404`).
