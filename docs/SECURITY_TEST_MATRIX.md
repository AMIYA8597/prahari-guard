# PRAHARI — Security Test Matrix (Final Post-Remediation Status)

> **Last Updated:** 2026-12-13 (live DB rows re-run against local Supabase: 81 passed, 2 skipped)
> **Rule:** Tests not executed against live Docker/Postgres/Redis services are explicitly marked `NOT_RUN_ENV`.

| Test ID | Category | Scenario / Control Verified | Target File / Test Function | Status |
| --- | --- | --- | --- | --- |
| `ST-AUTH-01` | Identity | Valid RS256/ES256 JWT via JWKS & unknown-`kid` refresh (rate-capped) | `test_auth.py`, `test_api_hardening.py` | **PASS** |
| `ST-AUTH-02` | Identity | Reject expired (`>5s`), wrong `aud`/`iss`, `alg=none`, wrong signing key | `test_auth.py`, `test_pentest_scenarios.py` (`PT-AUTH-01`) | **PASS** |
| `ST-AUTH-03` | Identity | Ignore JWT `user_metadata.role`/`app_metadata.role`; enforce `memberships` & `X-Prahari-Tenant` | `test_auth.py`, `test_pentest_scenarios.py` (`PT-AUTH-04`) | **PASS** |
| `ST-AUTH-04` | Identity | Enforce `aal2` MFA for privileged roles; reject `aal1` on privileged routes (`403`) | `test_identity_authz.py`, `test_pentest_scenarios.py` (`PT-AUTH-02`) | **PASS** |
| `ST-AUTH-05` | Identity | Revoked session / logged-out JWT (`POST /v1/auth/logout` & `:revoke-sessions`) rejected (`401`) | `test_identity_authz.py`, `test_pentest_scenarios.py` (`PT-AUTH-03`) | **PASS** |
| `ST-AUTH-06` | Machine Auth | Signed HMAC-SHA256 API key, tampered sig, revoked key, replay nonce | `test_auth.py` (`T-AUTH-04`..`09`) | **PASS** |
| `ST-AUTHZ-01` | Authz / SoD | `BANK_ADMIN` blocked from granting `PLATFORM_ADMIN` or cross-platform API scopes | `test_identity_authz.py`, `test_authz.py` | **PASS** |
| `ST-AUTHZ-02` | Authz / SoD | `BANK_ADMIN` blocked from registering/promoting global `CHAMPION` model | `test_payments.py`, `test_identity_authz.py`, `test_authz.py` | **PASS** |
| `ST-AUTHZ-03` | Authz / SoD | Central `authorize()` blocks self-approval of holds, policies, STRs, AI drafts, evidence | `test_authz.py`, `test_identity_authz.py`, `test_evidence_files.py`, `test_pentest_scenarios.py` | **PASS** |
| `ST-AUTHZ-04` | IDOR / BOLA | Cross-tenant `404` across cases, holds, traces, evidence files | `test_holds.py`, `test_trace.py`, `test_evidence_files.py`, `test_pentest_scenarios.py` | **PASS** |
| `ST-DB-01` | Database RLS | Multi-tenant Postgres RLS isolation (`PRBA` vs `PRBB`, `FORCE RLS`) | `test_db_security.py` (offline static) / `test_schema_and_rls.py` (live DB) | **PASS (Offline) / PASS (Live Postgres, 2026-12-13)** |
| `ST-DB-02` | Database | Append-only triggers, schema-migration parity & AAD ciphertext binding | `test_db_metadata.py`, `test_db_security.py`, `test_audit_privacy.py` | **PASS (Offline) / PASS (Live Trigger, 2026-12-13)** |
| `ST-DB-03` | Database | SQL injection & mass-assignment payload rejection | `test_pentest_scenarios.py` (`PT-API-01`, `PT-API-02`) | **PASS** |
| `ST-API-01` | API Security | Pre-auth IP rate limit, JWKS refresh cooldown, `/internal/jobs/tick` replay protection | `test_api_hardening.py`, `test_internal_tick.py` | **PASS** |
| `ST-API-02` | API Security | `BodyLimitMiddleware` 413 w/ security headers, `Idempotency-Key`, CSV formula escape | `test_api_hardening.py`, `test_health.py`, `test_schemathesis.py` | **PASS** |
| `ST-API-03` | API Security | SSRF blocking (private IP, loopback, IMDS, DNS rebinding, `302` redirect block) | `test_workers_and_webhooks.py`, `test_pentest_scenarios.py` (`PT-NET-01`) | **PASS** |
| `ST-WEB-01` | Frontend | No `access_token` in `/api/auth/session` JSON; BFF proxy; CSRF Origin validation | `web/tests/security.test.ts` | **PASS** |
| `ST-WEB-02` | Frontend | CSP & headers (`next.config.ts`), unauth `/api/ai-artifacts` block (`401`), proxy traversal block (`400`) | `web/tests/security.test.ts`, `npm run build` | **PASS** |
| `ST-FILE-01` | Evidence | Filename sanitization, `..` traversal rejection, magic-byte sniffing, active-content block | `test_evidence_domain.py`, `test_evidence_files.py` | **PASS** |
| `ST-FILE-02` | Evidence | EICAR virus `REJECTED`, fail-closed `QUARANTINED` without ClamAV, cross-tenant `404` download | `test_evidence_files.py`, `test_evidence_domain.py` | **PASS** |
| `ST-AI-01` | AI / LLM | Prompt injection + zero-width Unicode evasion, forbidden tool calls, RAG tenant scope | `ai/tests/security/test_investigator_security.py`, `ai/tests/rag/test_rag_pipeline.py` | **PASS** |
| `ST-AI-02` | AI / LLM | Fail-closed suppression when `validate_investigation_draft` fails; `question` wrapped | `ai/tests/security/test_investigator_security.py` | **PASS** |
| `ST-ML-01` | ML / Graph | Zero-pickle JSON/ONNX inference + mandatory SHA-256 checksum; bounded trace DoS caps | `test_investigator_security.py`, `test_fusion_and_inference.py`, `test_pentest_scenarios.py` | **PASS** |
| `ST-AUD-01` | Audit / PII | Audit hash-chain verify + JWT/`prk_`/PAN/PII log redaction + security metrics counter | `test_audit_privacy.py`, `test_core.py` | **PASS** |
| `ST-SUP-01` | Supply Chain | Ruff, Mypy `--strict`, Bandit (`backend`+`ai`), `pip-audit`, Gitleaks, SBOM, `npm audit` | `poe check`, `poe cov`, `poe sec`, `ai bandit/pytest`, `gitleaks`, `generate_sbom.py` | **PASS (except 3 `web` major-bump CVEs documented)** |
| `ST-PEN-01` | PenTest | Adversarial scenarios across Identity, API, DB, Files, AI, Graph, Business Logic | `test_pentest_scenarios.py`, `PENETRATION_TEST_REPORT.md` | **PASS (Live DB run 2026-12-13; ZAP `NOT_RUN_ENV`)** |
