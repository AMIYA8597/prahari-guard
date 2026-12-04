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
