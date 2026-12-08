# PRAHARI — Security Implementation Status

> **Last Updated:** 2026-12-05 (Milestones 0–10 Completed)
> **Scope:** Part 1 (`backend/`, `supabase/`), Part 2 (`ai/`), Part 3 (`web/`), Infrastructure & CI (`.github/`, `docker-compose.yml`, `backend/Dockerfile`)
> **Truthfulness Policy:** Every status below reflects direct code inspection and executed tools. Controls blocked by absent host daemons (Docker Desktop / Postgres / Redis / ClamAV) are explicitly labeled and never claimed as live-verified.

## 1. Mandatory Product & Simulation Boundaries

PRAHARI is a controlled research and demonstration platform for Indian financial-services fraud intelligence. It **does not** connect to real bank core systems, execute real UPI/IMPS/NEFT/RTGS transactions, place real debit freezes on customer accounts, reverse/transfer real customer funds, issue legally binding regulatory orders, or access live interbank consortium feeds. All holds, STR/NCRP reports, evidence workflows, and traces remain simulated unless separately authorized.

## 2. Verification Snapshot (Post-Remediation Final Run)

| Check / Suite | Command | Result |
| --- | --- | --- |
| Backend lint, format, mypy `--strict`, unit+property+API+security | `uv run poe check` (in `backend/`) | **PASSED** — `ruff` clean (213 files), `mypy --strict` clean (141 source files), **233 passed**, 28 deselected (`integration`/`redis`/`e2e`/`perf`) |
| Backend coverage gates | `uv run poe cov` (in `backend/`) | **PASSED** — Overall **86.70%** (`>= 85%`), Domain **93.71%** (`>= 90%`) |
| Backend Bandit + `pip-audit` | `uv run poe sec` | **PASSED** — 0 Bandit findings, 0 `pip-audit` vulnerabilities |
| Backend live DB RLS / integration suite | `uv run poe test-int` | **NOT_RUN_ENV** — Docker Desktop offline & `supabase` CLI absent on evaluation host (`DOCKER_OFFLINE`) |
| AI lint, Bandit SAST & pytest suite | `uv run ruff check .; uv run bandit -r . -x ./.venv,./tests -q; uv run pytest` (in `ai/`) | **PASSED** — Ruff clean, **0 Bandit issues** (down from 10; zero `pickle`), **39 passed** |
| Web typecheck, ESLint, Vitest & Next.js build | `npm run check && npm run build` (in `web/`) | **PASSED** — `tsc` clean, ESLint `--max-warnings=0`, **24/24 Vitest tests passed**, 29 Next.js routes built |
| Web dependency audit (`--omit=dev`) | `npm audit --omit=dev` (in `web/`) | **OPEN MAJOR-BUMP CVEs** — 3 vulnerabilities (`postcss`/High, `zod`/High, `next`/Moderate requiring breaking major `next@16` / `zod@4`); CI enforces `--audit-level=critical` on `--omit=dev` |
| Secret scan (Gitleaks) | `gitleaks detect --source . --redact --no-banner` | **PASSED** — **0 leaks found** across 17 commits scanned using scoped `.gitleaks.toml` |
| Supply-chain SBOM | `python scripts/generate_sbom.py docs/sbom.cdx.json` | **PASSED** — CycloneDX 1.5 SBOM generated (1,131 components across `backend`, `ai`, `web`) |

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
| PostgreSQL RLS (`FORCE ROW LEVEL SECURITY`) | **Implemented but not tested** | Migrations `20261205120000` & `130000` + `test_db_security.py` offline tests pass; live DB execution `NOT_RUN_ENV` |
| Least-privilege DB roles (`prahari_api`, `prahari_worker`, `prahari_readonly`) | **Implemented but not tested** | `20261204151909_init_schema_roles_extensions.sql`, `20261205130000_evidence_files.sql`; live DB `NOT_RUN_ENV` |
| Input validation, pre-auth IP rate limiting, JWKS cooldown, tick replay | **Implemented and tested** | `security.py`, `internal_jobs.py`, `test_api_hardening.py` |
| Middleware header preservation on 413, CSV formula escaping, webhook redirect block | **Implemented and tested** | `main.py`, `holds.py`, `webhook.py`, `test_api_hardening.py`, `PT-NET-01` |
| BFF `HttpOnly` cookie session (no JWT in JSON), CSRF Origin checks, CSP headers | **Implemented and tested** | `web/src/app/api/{auth/session,proxy/[...path],ai-artifacts}/route.ts`, `next.config.ts`, `web/tests/security.test.ts` |
| Evidence upload quarantine, magic-byte sniffing, fail-closed scan & download | **Implemented and tested** | `domain/evidence.py` (98% unit cov), `local_evidence.py`, `api/v1/evidence.py`, `test_evidence_files.py` (host ClamAV absent -> fail-closed `QUARANTINED`) |
| AI investigator read-only boundaries, Unicode evasion normalization, fail-closed validator | **Implemented and tested** | `ai/investigator/{safety,llm,graph}.py`, `ai/rag/retrieval.py`, `test_investigator_security.py` |
| ML artifact safe JSON/ONNX serialization & SHA-256 verification (zero pickle) | **Implemented and tested** | `ai/calibration/calibrator.py`, `ai/models/{payer,mule}/model.py`, 3 manifests updated, `bandit` 0 issues |
| Hash-chained append-only audit log & AAD-bound PII encryption | **Implemented and tested** | `adapters/db/audit.py`, `holds_repo.py`, `trace_repo.py`, `test_db_security.py`, `test_audit_privacy.py` |
| PII/credential-redacting structured logging & Prometheus security metrics | **Implemented and tested** | `core/logging.py` (`emit_security_event`), `core/metrics.py`, `test_audit_privacy.py` |
| Supply-chain scanning, hardened Docker/Compose, CI security gates & SBOM | **Implemented and tested** | `.gitleaks.toml`, `backend/Dockerfile`, `docker-compose.yml`, `.github/workflows/ci.yml`, `scripts/generate_sbom.py` |
