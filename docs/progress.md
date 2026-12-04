# PRAHARI — Phase Progress Log

Block A saved.
Block S saved completely (S1–S16 across docs/system-design.md, data-model.md, domain-rules.md, sop-interpretation.md, algorithms.md, api.md, security-baseline.md, observability.md, testing.md, ci-and-repo.md, layer-contracts.md), plus Appendix 1 (docs/configuration.md) and Appendices 2–4 (docs/appendices.md). Ready for Phase B0.

## Phase B0 report — Repository bootstrap and engineering tooling
Plan followed: yes (with 2 host/CLI adaptations: Supabase CLI v3.5.0 generated `supabase/config.jsonc` instead of `config.toml`, and `poe db-*` tasks invoke `npx --yes supabase` because global `supabase` binary is not on PATH; pre-existing prototype files were archived into gitignored `_legacy/` per Amiya's confirmation, and planned license `MIT` was recorded without adding `LICENSE` yet)
Done:
- Archived pre-existing prototype files to `_legacy/` (excluded in `.gitignore`) and switched to branch `phase/b00-bootstrap`.
- Created root configuration: `.gitattributes`, `.gitignore`, `.editorconfig`, `README.md`, `docker-compose.yml` (`redis:7-alpine`), `.pre-commit-config.yaml`, `.secrets.baseline`, and `.github/` (`workflows/ci.yml`, `pull_request_template.md`, `CODEOWNERS`, `dependabot.yml`).
- Created `backend/pyproject.toml` (`requires-python = ">=3.12,<3.13"`, hatchling `src/` layout, Ruff with `Clock` banned-API rules, `mypy --strict`, pytest markers, coverage config, poe tasks) and locked dependencies in `backend/uv.lock` via `uv add`.
- Created `backend/src/prahari/` package skeleton, `main.py` (`create_app()` with `GET /health/live`), `cli/app.py`, and tests `tests/api/test_health.py` + `tests/unit/test_cli_smoke.py`.
- Initialized `supabase/config.jsonc` (`project_id = "prahari"`, `prahari` schema excluded from Data API), wrote `docs/adr/template.md` and `docs/adr/0001`–`0010`, `docs/interview-notes.md`, `ml/README.md`, `web/README.md`, and updated `AGENTS.md` Key Commands.
- Verified `detect-secrets` pre-commit hook blocks a temporary file containing a fake AWS access key (`AKIA...`), then removed and unstaged the temporary file.
Files created/changed: `.gitattributes`, `.gitignore`, `.editorconfig`, `.pre-commit-config.yaml`, `.secrets.baseline`, `.github/CODEOWNERS`, `.github/dependabot.yml`, `.github/pull_request_template.md`, `.github/workflows/ci.yml`, `AGENTS.md`, `README.md`, `docker-compose.yml`, `backend/pyproject.toml`, `backend/uv.lock`, `backend/src/prahari/**`, `backend/tests/**`, `docs/adr/template.md`, `docs/adr/0001`–`0010`, `docs/interview-notes.md`, `docs/progress.md`, `ml/README.md`, `supabase/.gitignore`, `supabase/config.jsonc`, `web/README.md`
Commands run and results: lint=ok (ruff format-check + ruff check passed on 32 files), mypy=ok (strict, 0 issues in 21 source files), unit=1 passed (1 api test also passed = 2 passed total), integration=0 run (not applicable in B0), sec=ok (bandit 0 issues, pip-audit 0 vulnerabilities), pre-commit=ok (all 10 hooks passed), coverage domain=100% (0 stmts) overall=100% (13/13 stmts)
Key tests added: `tests/api/test_health.py::test_health_live`, `tests/unit/test_cli_smoke.py::test_cli_help`
Open issues / risks:
- Docker Desktop daemon was not running on the host during B0 (`//./pipe/dockerDesktopLinuxEngine` not found), so `docker compose up -d redis` was not executed yet; Docker Desktop must be started before Phase B1 (`supabase start` and Redis).
- `poe db-start`/`db-stop`/`db-reset` currently use `npx --yes supabase` because `supabase` CLI is not installed globally via Scoop; works via Node/npx 3.5.0, or Scoop install can be run anytime.
Interview notes:
- Enforcing `datetime.now()`/`time.time()` bans at lint time via Ruff `TID251` guarantees all downstream RBI SOP day-counting and lag logic uses an injected `Clock` for deterministic testing.
- Separating `domain/`, `ports/`, `application/`, `adapters/`, and `api/` inside a single deployable modular monolith preserves ACID transactions today while keeping service extraction mechanical later.
- Using `detect-secrets` baseline + Gitleaks in CI + Ruff + strict Mypy establishes a zero-trust hygiene gate from commit #1.
Next: B1

## Phase B1 report — Database schema, roles, RLS and partitions
Plan followed: yes (implemented all 13 migrations, `seed.sql`, role/vault scripts, `domain/enums.py`, `adapters/db/tables.py`, CI integration job, docs, and `T-DB-01`..`T-DB-08` tests on branch `phase/b01-schema`; live `supabase start` / `poe test-int` execution is blocked on this host because Docker Desktop service `com.docker.service` is stopped and requires elevation/UI start)
Done:
- Created all 13 SQL migrations under `supabase/migrations/` matching S7.2–S7.5 (schema `prahari`, `pgcrypto`/`pg_cron`/`pg_net`, roles `prahari_api`/`prahari_worker`/`prahari_readonly`, 48 tables including monthly partitioned `transactions` and `payment_decisions`, append-only triggers on `audit_log` and `*_events`, `protect_decision_snapshot()`, RLS across all 34 tenant-scoped tables + consortium/system tables, `consortium_lookup()`, `ping_api_tick()`, and `cron.schedule()` jobs).
- Created idempotent `supabase/seed.sql` for `PLATFORM`, `PRHUB`, `PRBA`, `PRBB`, `PRBC` and `app_config('tick')`.
- Created `backend/scripts/set_db_role_passwords.py` and `backend/scripts/create_vault_secret.py` (with `--remote --i-understand-this-changes-a-remote-db` guard) and wired them into `poe db-reset`.
- Implemented all 51 `StrEnum`s in `backend/src/prahari/domain/enums.py` and all 48 SQLAlchemy Core `Table` definitions in `backend/src/prahari/adapters/db/tables.py`.
- Added integration test harness (`tests/integration/conftest.py`, `tests/factories/db_rows.py`) and `tests/integration/test_schema_and_rls.py` (`T-DB-01`..`T-DB-08` covering all 34 tenant-scoped tables + `test_decision_immutability_trigger`), plus static migration/table parity unit tests in `tests/unit/test_db_metadata.py`.
- Added the `integration` job in `.github/workflows/ci.yml` and updated `docs/data-model.md` (Postgres 17 target, Mermaid `erDiagram`, RLS matrix, partitioning & retention notes) and `docs/interview-notes.md`.
Files created/changed: `supabase/migrations/*.sql` (13 files), `supabase/seed.sql`, `backend/pyproject.toml`, `backend/scripts/set_db_role_passwords.py`, `backend/scripts/create_vault_secret.py`, `backend/src/prahari/domain/enums.py`, `backend/src/prahari/adapters/db/tables.py`, `backend/tests/integration/conftest.py`, `backend/tests/factories/db_rows.py`, `backend/tests/integration/test_schema_and_rls.py`, `backend/tests/unit/test_db_metadata.py`, `.github/workflows/ci.yml`, `docs/data-model.md`, `docs/interview-notes.md`, `docs/progress.md`
Commands run and results: lint=ok (ruff format-check + ruff check passed on `src`, `tests`, `scripts`), mypy=ok (`mypy --strict src` 0 issues in 23 files; `scripts` also clean), unit=4 passed (`test_cli_smoke.py`, `test_db_metadata.py` x3) + api=1 passed (`test_health.py`), integration=0 run (10 tests collected and deselected; `poe db-start` / `poe test-int` blocked because Docker Desktop daemon is stopped), sec=ok (bandit 0 issues, pip-audit 0 vulnerabilities), coverage domain=100% (266/266 stmts) overall=100% (330/330 stmts)
Key tests added: `tests/unit/test_db_metadata.py` (3 assertions), `tests/integration/test_schema_and_rls.py` (`test_t_db_01_migrations_applied` .. `test_t_db_08_consortium_isolation_and_lookup`, `test_decision_immutability_trigger` — written, awaiting live Postgres)
Open issues / risks:
- **Docker Desktop stopped:** `com.docker.service` is stopped and `Start-Service` requires elevation (`Cannot open com.docker.service`), so `supabase start`, `poe db-reset`, and `poe test-int` (`T-DB-01`..`T-DB-08`) have NOT been executed yet against live Postgres. Start Docker Desktop manually and run `uv run poe db-start; uv run poe db-reset; uv run poe test-int` before merging `phase/b01-schema`.
- **Supabase extension placement:** `pg_cron` (`with schema pg_catalog`) and `pg_net` placement should be confirmed on first `supabase db reset`.
Interview notes:
- Defence-in-depth multi-tenancy combines explicit transaction scoping with `FORCE ROW LEVEL SECURITY` on dedicated app roles (`prahari_api`, `prahari_worker`) rather than relying solely on ORM/SQL `WHERE` clauses.
- `SECURITY DEFINER` RPCs (`consortium_lookup`) with `SET search_path = ''` and bounded array size enable cross-bank fraud signal lookups without granting direct read access to consortium tables.
- Monthly range partitioning without a default partition + `BEFORE UPDATE OR DELETE` append-only triggers + `protect_decision_snapshot()` establish hard database-level guarantees for auditability and storage lifecycle.
Next: Verify `poe db-start; poe db-reset; poe test-int` with Docker Desktop running, then proceed to B2.
