# Runbook: Deploy & Free-Tier Hosting

## Local Stack (Windows 11 PowerShell)

1. Start Redis (`redis:7-alpine`): `docker compose up -d redis`
2. Start Supabase Postgres & apply migrations + synthetic seed:
   ```powershell
   uv --directory backend run poe db-start
   uv --directory backend run poe db-reset
   ```
3. Generate non-secret keys (`backend\scripts\gen_keys.py`) and populate `backend\.env` (never commit `.env`).
4. Start the API: `uv --directory backend run poe dev` (the in-process worker runs only with `RUN_INPROCESS_WORKER=true`; default `false`, otherwise run `uv --directory backend run poe worker`)

Full container stack (alternative to steps 2–4): `docker compose --profile app up -d --build`.
The one-shot `migrate` service applies `supabase/migrations` and the synthetic seed, then sets the
`prahari_api` / `prahari_worker` passwords (from `PRAHARI_API_DB_PASSWORD` /
`PRAHARI_WORKER_DB_PASSWORD`, local-dev defaults otherwise). It shares the postgres container's
network namespace, so the scripts' loopback-only guards still apply. `api` and `worker` start only
after it succeeds, and `web` waits for the API's `/health/ready`.

### Monthly partitions

`transactions` and `payment_decisions` are partitioned by month. The worker calls
`prahari.ensure_monthly_partitions` on its first tick and then at most every 6 hours (current
month −1 through +2), so no pg_cron job is required. Manual run (worker role):
`uv --directory backend run prahari partitions ensure`. New partitions are locked down exactly like
the existing ones; never grant app roles direct access to a partition.

### Scheduler secrets

- `.github/workflows/ticker.yml` fails if `secrets.PRAHARI_TICK_SECRET` is empty or
  `vars.PRAHARI_TICK_URL` is not `https://`.
- `.github/workflows/keepalive.yml` requires `vars.PRAHARI_HEALTH_URL` to end with
  `/health/ready`; `/health/live` never queries Postgres, so it cannot keep a free project active.

### App-role passwords

`backend/scripts/set_db_role_passwords.py` (and `dev_create_users.py`) refuse non-loopback hosts
unless `--remote --i-understand-this-changes-a-remote-db` is passed. For a remote database,
`PRAHARI_API_DB_PASSWORD` and `PRAHARI_WORKER_DB_PASSWORD` are mandatory (≥ 24 characters); the
local-dev defaults are never used remotely.

## Remote Hosting (Render / Hugging Face Spaces + Supabase Mumbai + Upstash)

- **Database:** Supabase Free Project in `ap-south-1` (Mumbai). Connect via **Supavisor session pooler** (or transaction pooler with `DB_STATEMENT_CACHE_SIZE=0`) using the least-privilege role `prahari_api.<project_ref>` — never `postgres` or `service_role`.
- **Migrations:** Run `supabase link --project-ref <ref>` and `supabase db push` (never `db reset` on remote).
- **After pushing `20261212130000_case_notes_encrypted_body`:** deploy the API/worker, then run `prahari encrypt-case-notes --dry-run` and `prahari encrypt-case-notes` once (see `rotate-keys.md`).
- **Scheduler:** Store `TICK_SECRET` in Supabase Vault (`prahari_tick_secret`), set `prahari.app_config('tick')` to your HTTPS `/internal/jobs/tick` URL, and set the GitHub Actions variable `PRAHARI_TICK_URL` and secret `PRAHARI_TICK_SECRET` for backup cron (`.github/workflows/ticker.yml` & `.github/workflows/keepalive.yml`).
- **Smoke check:** `GET /health/ready` returns `200`, `ENV=prod` unmounts `/v1/dev/*` (`404`).
