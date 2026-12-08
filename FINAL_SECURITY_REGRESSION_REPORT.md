# PRAHARI Final Security Regression Report

- **Date**: 2026-12-05
- **Scope**: Cross-stack revalidation of Part 1 Backend/DB, Part 2 AI/ML, Part 3 Next.js BFF/Frontend, Part 4 Hardening, and Part 5 Integration changes.

---

## 1. Automated Security Tooling Results (Executed 2026-12-05)

| Layer / Check | Command | Result |
| --- | --- | --- |
| **Backend SAST (`bandit`)** | `Set-Location backend; uv run poe sec` | **PASS** — `0` issues in `src/` |
| **Backend Supply Chain (`pip-audit`)** | `Set-Location backend; uv run poe sec` | **PASS** — `No known vulnerabilities found` (1 local editable package skipped cleanly) |
| **AI/ML SAST (`bandit`)** | `Set-Location ai; uv run bandit -r . -x ./.venv,./tests -q` | **PASS** — `0` issues |
| **Repository Secrets Scan (`gitleaks`)** | `gitleaks detect --source . --redact --no-banner` | **PASS** — `17 commits scanned (~2.42 MB)`, **no leaks found** |
| **Live `.env` Exposure Check** | Workspace filesystem check | **PASS** — Only template `backend/.env.example` and `web/.env.example` present |
| **SBOM Generation (CycloneDX 1.5)** | `python scripts/generate_sbom.py evidence/sbom.cdx.json` | **PASS** — Generated `1131` tracked components across `backend`, `ai`, and `web` |
| **Frontend Prod Dependency Audit** | `Set-Location web; npm audit --omit=dev` | **OPEN FINDINGS (3)** — Transitive `postcss <=8.5.22` via `next` (fix requires Next 16 breaking upgrade) and `zod <4.6.6` (fix requires Zod 4 breaking upgrade) |

---

## 2. Regression Verification of Security Controls

| Security Control Domain | Test Suite(s) | Verified Outcome |
| --- | --- | --- |
| **Authentication, Session Cookie & Token Revocation** | `backend/tests/security/test_identity_authz.py` + `web/tests/security.test.ts` + `web/e2e/journeys.spec.ts` | Expired JWT rejected (`401`), session cookie stays `httpOnly` (`secure` gated on HTTPS/prod), BFF CSRF same-origin enforced, admin session revocation active in UI & API. |
| **Multi-Tenant Isolation (App + Storage)** | `backend/tests/api/test_reconciled_contracts.py` + `web/e2e/journeys.spec.ts` (Journeys B & G) | Foreign tenant IDs return `404`; tenant-filtered admin UI restricts cross-bank escalation. |
| **Database RLS & Schema Parity** | `backend/tests/security/test_db_security.py` + `backend/tests/unit/test_db_metadata.py` + `test_transaction_concurrency.py` | Metadata/AAD parity passes in unit tests. **Live Postgres RLS execution (`poe test-int`) is `NOT_RUN_ENV (DOCKER_OFFLINE)`** while Docker Desktop is stopped. |
| **Evidence Quarantine & Malware Guard** | `backend/tests/security/test_evidence_files.py` + `backend/tests/unit/test_transaction_concurrency.py` + E2E Journey G | Unscanned `QUARANTINED` or `INFECTED` files blocked from download; traversal/magic-byte validation enforced. |
| **AI/ML Integrity & Prompt Injection Guard** | `ai/tests/security/test_investigator_security.py` + `ai/tests/integration/test_backend_bridge.py` | Zero `pickle` deserialization; JSON calibrators + SHA-256 manifest checks pass; prompt-injection tests pass (`1.0` detection rate). |
| **PII & Log Redaction** | `backend/tests/security/test_audit_privacy.py` + `backend/tests/unit/test_resilience_and_observability.py` | `redact_pii_processor` scrubs sensitive field names, JWTs, API keys, PANs, emails, VPAs, mobile numbers, and account digit strings. |
