# PRAHARI — Security Implementation Status

> **Last Updated:** 2026-12-13 (full-repo review re-run; earlier snapshot 2026-12-05)
> **Scope:** Part 1 (`backend/`, `supabase/`), Part 2 (`ai/`), Part 3 (`web/`), Infrastructure & CI (`.github/`, `docker-compose.yml`, `backend/Dockerfile`)
> **Truthfulness Policy:** Every status below reflects direct code inspection and executed tools. Controls blocked by absent host daemons (Docker Desktop / Postgres / Redis / ClamAV) are explicitly labeled and never claimed as live-verified.

## 1. Mandatory Product & Simulation Boundaries

PRAHARI is a controlled research and demonstration platform for Indian financial-services fraud intelligence. It **does not** connect to real bank core systems, execute real UPI/IMPS/NEFT/RTGS transactions, place real debit freezes on customer accounts, reverse/transfer real customer funds, issue legally binding regulatory orders, or access live interbank consortium feeds. All holds, STR/NCRP reports, evidence workflows, and traces remain simulated unless separately authorized.

## 2. Verification Snapshot (2026-12-13 re-run)

| Check / Suite | Command | Result |
| --- | --- | --- |
| Backend lint, format, mypy `--strict`, unit+property+API+security | `uv run poe check` (in `backend/`) | **PASSED** — `ruff` format/lint clean, `mypy --strict` clean, **343 passed**, 58 deselected (`integration`/`api`/`redis`/`e2e`/`perf`) |
| Backend coverage gates | `uv run poe cov` (in `backend/`) | **PASSED** — Overall **85.38%** (`>= 85%`), Domain **94.19%** (`>= 90%`) |
| Backend Bandit + `pip-audit` | `uv run poe sec` | **PASSED** — 0 Bandit findings, 0 `pip-audit` vulnerabilities. `orjson` 3.13.0 (PYSEC-2026-4403/4404/4405/4406, no fixed release) was removed as a direct dependency; the two call sites now use stdlib `json` / `JSONResponse` |
| Backend live DB RLS / integration suite | `uv run poe test-int` | **PASSED (2026-12-13, local Supabase)** — 81 passed, 2 skipped. Re-runs need Docker Desktop + `supabase start`; without them the DB tests fail to connect (not a code failure). API subset (`-m api`, no DB): 34 passed |
| AI format, lint, mypy, Bandit & pytest suite | `uv run ruff format --check .; uv run ruff check .; uv run mypy .; uv run bandit -r . -x ./.venv,./tests -q; uv run pytest` (in `ai/`) | **PASSED** — Ruff clean, mypy clean (170 files), **0 Bandit issues**, **87 passed** |
| Web typecheck, ESLint, Vitest & Next.js build | `npm run check && npm run build` (in `web/`) | **PASSED** — `tsc` clean, ESLint `--max-warnings=0`, **56/56 Vitest tests passed** (8 files); Playwright journeys 6/6 on Next 16.5.0 |
| Web dependency audit (`--omit=dev`) | `npm audit --omit=dev` (in `web/`) | **PASSED** — 0 vulnerabilities after the `next@16` / `zod@4` upgrades; CI enforces `--audit-level=high` |
| Secret scan (Gitleaks) | `gitleaks detect --source . --redact --no-banner`; `gitleaks dir . --redact` | **PASSED** — history: **0 leaks** across 29 commits. Working tree: the only 2 hits outside `.venv`/`node_modules` were synthetic `b"c" * 32` test keys, now covered by a narrow `.gitleaks.toml` allowlist |
| Supply-chain SBOM | `python scripts/generate_sbom.py docs/sbom.cdx.json` | **PASSED** — CycloneDX 1.5 SBOM regenerated 2026-12-13 (1,148 components across `backend`, `ai`, `web`; the one `orjson` entry is the `ai/` transitive dependency) |
| AI dependency audit | `uv run pip-audit --skip-editable` (in `ai/`) | **OPEN** — `orjson` 3.13.0 (4 PYSEC-2026 advisories, no fixed release) is a transitive dependency of `langgraph-sdk` / `langsmith` and cannot be removed; this CI step fails until upstream ships a fix or the risk is formally accepted (see `SECURITY_RISK_REGISTER.md`) |

## 3. Control Status Matrix (Post-Remediation)

Status labels: **Implemented and tested** | **Implemented but not tested** | **Partially implemented** | **Planned** | **Not applicable**

| Control Area | Current Status | Evidence / Notes |
| --- | --- | --- |
| JWT verification (`iss`, `aud`, `exp`, `nbf`, `alg` allowlist, `5s` leeway) | **Implemented and tested** | `backend/src/prahari/api/security.py`, `test_auth.py`, `test_pentest_scenarios.py` (`PT-AUTH-01`) |
| MFA / `aal2` enforcement for privileged roles (`prod` strict) | **Implemented and tested** | `settings.py` (`REQUIRE_PRIVILEGED_MFA`), `api/security.py` `require()`, `test_identity_authz.py`, `PT-AUTH-02` |
| Session revocation / logout invalidation | **Implemented and tested** | `TokenRevocationStore`, `POST /v1/auth/logout`, `:revoke-sessions`, `test_identity_authz.py`, `PT-AUTH-03` |
| Machine API key + HMAC-SHA256 + nonce replay | **Implemented and tested** | `api/security.py`, `nonce_store.py`, `test_auth.py` |
| Central `authorize(actor, action, resource, context)` service | **Implemented and tested** | `application/authz.py`, `domain/authz.py` (97% unit cov), `test_authz.py`, `test_identity_authz.py` |
| Tenant & cross-role privilege escalation & global model guards | **Implemented and tested** | `admin_auth.py`, `admin_models.py`, `admin_service.py` (SoD + `RETIRED` policy fix), `test_identity_authz.py` |
| PostgreSQL RLS (`FORCE ROW LEVEL SECURITY`) | **Implemented and tested** | Migrations `20261205120000`, `130000`, `20261213090000`; live run 2026-12-13 (`test_schema_and_rls.py`, `test_review_hardening_db.py`, `test_m2_db_boundaries.py`) |
| Least-privilege DB roles (`prahari_api`, `prahari_worker`, `prahari_readonly`) | **Implemented and tested** | `20261204151909_init_schema_roles_extensions.sql`, `20261205130000_evidence_files.sql`; privileges asserted as the app roles in `test_m2_db_boundaries.py` and `test_review_hardening_db.py` (live run 2026-12-13) |
| Input validation, pre-auth IP rate limiting, JWKS cooldown, tick replay | **Implemented and tested** | `security.py`, `internal_jobs.py`, `test_api_hardening.py` |
| Middleware header preservation on 413, CSV formula escaping, webhook redirect block | **Implemented and tested** | `main.py`, `holds.py`, `webhook.py`, `test_api_hardening.py`, `PT-NET-01` |
| BFF `HttpOnly` cookie session (no JWT in JSON), CSRF Origin checks, CSP headers | **Implemented and tested** | `web/src/app/api/{auth/session,proxy/[...path],ai-artifacts}/route.ts`, `next.config.ts`, `web/tests/security.test.ts` |
| Evidence upload quarantine, magic-byte sniffing, fail-closed scan & download | **Implemented and tested** | `domain/evidence.py` (98% unit cov), `local_evidence.py`, `api/v1/evidence.py`, `test_evidence_files.py` (host ClamAV absent -> fail-closed `QUARANTINED`) |
| AI investigator read-only boundaries, Unicode evasion normalization, fail-closed validator | **Implemented and tested** | `ai/investigator/{safety,llm,graph}.py`, `ai/rag/retrieval.py`, `test_investigator_security.py` |
| ML artifact safe JSON/ONNX serialization & SHA-256 verification (zero pickle) | **Implemented and tested** | `ai/calibration/calibrator.py`, `ai/models/{payer,mule}/model.py`, 3 manifests updated, `bandit` 0 issues |
| Hash-chained append-only audit log & AAD-bound PII encryption | **Implemented and tested** | `adapters/db/audit.py`, `holds_repo.py`, `trace_repo.py`, `test_db_security.py`, `test_audit_privacy.py` |
| PII/credential-redacting structured logging & Prometheus security metrics | **Implemented and tested** | `core/logging.py` (`emit_security_event`), `core/metrics.py`, `test_audit_privacy.py` |
| Supply-chain scanning, hardened Docker/Compose, CI security gates & SBOM | **Implemented and tested** | `.gitleaks.toml`, `backend/Dockerfile`, `docker-compose.yml`, `.github/workflows/ci.yml`, `scripts/generate_sbom.py` |
