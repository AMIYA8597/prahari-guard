# Prahari Backend — CI/CD and Repository Maintenance (v1.0)

> Source: PRAHARI Layer 1 Backend Master Prompt Pack — Block S, Section S14.

## S14. CI/CD and repository maintenance

- **Branching:** `main` protected (PR + green CI required). One branch per phase: `phase/b04-ingestion`. Conventional Commits (`feat:`, `fix:`, `test:`, `docs:`, `refactor:`, `chore:`, `perf:`, `ci:`), with scope (e.g. `feat(holds): …`).
- **`ci.yml` (on PR and push to main):** checkout → `astral-sh/setup-uv` → `uv sync --frozen` → lint/format/type/bandit/pip-audit → unit + property → `supabase/setup-cli` → `supabase start` (exclude services not needed, per current CLI flags) → `supabase db reset` → Redis service container → integration + API + Schemathesis → coverage upload as artifact → export OpenAPI and fail on unreviewed diff → build Docker image (no push) → gitleaks scan.
- **`ticker.yml`:** `schedule: cron "*/5 * * * *"` + `workflow_dispatch`; computes the HMAC tick signature with `secrets.PRAHARI_TICK_SECRET` (the job fails if it is empty) and POSTs to the deployed `/internal/jobs/tick`. Note: GitHub may delay scheduled runs, and disables them after 60 days without repository activity on public repos.
- **`keepalive.yml`:** every 3 days (`0 6 */3 * *`) GET `/health/ready` (the URL must end with `/health/ready`) to keep the free Supabase project active.
- **Releases:** SemVer tags `v0.x.y`; `CHANGELOG.md` generated from Conventional Commits (git-cliff or commitizen); GitHub Release notes.
- **Dependencies:** Dependabot (GitHub Actions + Python) weekly; merge only with green CI.
- **Docs:** ADRs in `docs/adr/` (template: context, decision, alternatives, consequences). Initial ADRs: 0001 modular monolith + hexagonal; 0002 Supabase CLI SQL migrations over Alembic; 0003 SQLAlchemy Core over ORM; 0004 Postgres queue + outbox over an external broker; 0005 deadlines as data + sweepers (free-tier scheduling); 0006 integer paise; 0007 keyed HMAC identities (OPRF later); 0008 RLS as defence in depth with dedicated roles; 0009 rule DSL without `eval`; 0010 baseline heuristic models behind ports.
- **PR template:** what/why, phase, tests added, screenshots/outputs, checklist (rules R1–R31 spot-check, docs updated, no secrets).
- **CODEOWNERS:** `* @AMIYA8597`.
