# PRAHARI — Production Security Readiness Checklist

> **Evaluated:** 2026-12-05 (Milestone 10 Review)
> **Decision Basis:** Automated checks, static/dynamic security tests executed in this environment, and explicit environmental blocks (`DOCKER_OFFLINE`).

| Category | Check Item | Status | Evidence / Blocker |
| --- | --- | --- | --- |
| **Boundaries** | Clear simulated/non-banking disclaimers across UI, API exports, docs | **PASS** | `SECURITY.md`, STR/NCRP payloads, `web/` banners |
| **Auth & MFA** | Strict JWT validation (`iss`, `aud`, `exp`, `nbf`, `alg`, 5s leeway) & `aal2` MFA in `prod` | **PASS** | `api/security.py`, `settings.py`, `test_identity_authz.py`, `test_pentest_scenarios.py` |
| **Session Security** | `POST /v1/auth/logout` + `:revoke-sessions` + BFF `HttpOnly` cookies (no JWT in JSON) | **PASS** | `admin_auth.py`, `web/src/app/api/auth/session/route.ts`, `web/tests/security.test.ts` |
| **Authorization & SoD** | Central `authorize()` service + maker-checker on holds, policies, STRs, AI drafts, models, evidence | **PASS** | `application/authz.py`, `domain/authz.py` (97% unit coverage) |
| **Database & RLS** | `FORCE ROW LEVEL SECURITY` on all tenant, system, evidence & hub tables; AAD encryption | **PARTIAL (`NOT_RUN_ENV`)** | Migrations `20261205120000` & `130000` pass `test_db_metadata.py`; live Postgres `poe test-int` blocked (`DOCKER_OFFLINE`) |
| **Evidence Security** | Filename sanitization, magic-byte sniffing, fail-closed quarantine, EICAR/ClamAV port | **PASS (Host ClamAV Absent)** | `domain/evidence.py` (98% unit cov), `local_evidence.py`, `test_evidence_files.py` |
| **AI & ML Security** | Zero `pickle.load` in `ai/`, mandatory SHA-256 verification, fail-closed investigator validation | **PASS** | `ai/` 39/39 pytest passed, `bandit` 0 issues, JSON/ONNX artifacts verified |
| **Logging & Privacy** | Redacted `structlog` (JWT/`prk_`/PAN/PII) + `prahari_security_events_total` metrics + audit hash chain | **PASS** | `core/logging.py`, `core/metrics.py`, `test_audit_privacy.py` |
| **Supply Chain & Secrets** | Zero secrets (`gitleaks` exit 0), CycloneDX SBOM (`docs/sbom.cdx.json`), hardened Docker/CI | **PARTIAL (`npm audit`)** | `gitleaks` 0 leaks, `pip-audit` 0 CVEs, `backend` & `ai` Bandit 0 issues; `web` has 3 `--omit=dev` major-bump CVEs (`next`/`postcss`/`zod`) |
| **External Readiness** | Independent external pentest, managed WAF/TLS termination, managed KMS/ClamAV daemon, live Postgres RLS CI run | **BLOCKED / PENDING** | Required prior to real banking pilot or production go-live |

## Final Production-Readiness Decision: **CONDITIONAL GO — Restricted demonstration only**

> **Live Banking / Production Status:** Explicitly **NOT APPROVED** for real customer data, live banking integrations, or external regulated use until all 4 Go-Live blockers below are verified complete. Restricted strictly to controlled synthetic demonstration environments.

### Mandatory Go-Live Blockers (Must Clear Before Any Production Approval)
1. **Run `poe test-int` against live PostgreSQL (`supabase start` / CI)** verifying migrations `20261205120000` and `20261205130000`, `FORCE ROW LEVEL SECURITY`, triggers, and `prahari_api` role isolation (`DOCKER_OFFLINE` on evaluation workstation).
2. **Deploy managed malware daemon (`clamd`)** in runtime infrastructure (current `FailClosedMalwareScanner` holds uploads in `QUARANTINED` rather than approving when `clamscan` is absent).
3. **Remediate or formally accept `web/` runtime major upgrades (`zod` High DoS CVE, `next`/`postcss` High CSS CVE)** during scheduled Next 16 / Zod 4 migration.
4. **Provision managed KMS/Secrets Manager, HTTPS reverse-proxy/WAF, centralized SIEM log sink**, and obtain independent third-party penetration testing + formal regulatory/legal sign-off before handling non-synthetic data.
