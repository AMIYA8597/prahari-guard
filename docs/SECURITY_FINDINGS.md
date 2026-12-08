# PRAHARI — Security Findings Register

> **Discovery Date:** 2026-12-05 (Milestone 0) | **Final Review:** 2026-12-05 (Milestone 10)
> **Severity Framework:** CVSS v3.1 Base Score (reasoning documented per finding).
> **Policy:** Only findings directly evidenced in repository files or scanner outputs are listed as confirmed findings. Remediation claims are backed by executed tests (`Implemented & Verified`) or explicitly qualified where external dependencies remain (`Partial / Accepted Risk` or `Blocked by Env`).

---

## Summary Table

| Finding ID | Severity (CVSS) | Affected Component | Summary | Impl. Status | Verif. Status |
| --- | --- | --- | --- | --- | --- |
| `SEC-001` | **Critical (9.1)** | `backend/.../api/v1/admin_auth.py`, `api/schemas/admin.py` | `BANK_ADMIN` can assign `PLATFORM_ADMIN` / `CONSORTIUM_OPERATOR` or mint API clients with platform/consortium scopes | **Remediated** | **Verified (`test_identity_authz.py`)** |
| `SEC-002` | **High (8.2)** | `backend/.../api/v1/admin_models.py`, `domain/authz.py`, `payments_repo.py` | Any `BANK_ADMIN` can register & promote global `CHAMPION` ML models across all tenants without SoD; `models` table lacks RLS | **Remediated** | **Verified (`test_identity_authz.py`, `test_payments.py`; RLS migration offline-checked)** |
| `SEC-003` | **High (8.1)** | `web/src/app/api/auth/session/route.ts`, `web/next.config.ts`, `web/src/app/api/ai-artifacts/route.ts` | `HttpOnly` token leaked in JSON to browser JS; missing Next.js CSP/headers & CSRF Origin checks; unauthenticated `/api/ai-artifacts` | **Remediated** | **Verified (`web/tests/security.test.ts`, `npm run build`)** |
| `SEC-004` | **High (7.8)** | `ai/models/payer/model.py`, `ai/models/mule/model.py`, `ai/calibration/calibrator.py` | Unsafe `pickle.load` (`CWE-502`) with optional `expected_sha256=None` | **Remediated** | **Verified (`ai bandit` 0 issues, 39/39 `ai pytest` passed)** |
| `SEC-005` | **High (7.5)** | `backend/.../api/security.py`, `api/v1/admin_auth.py` | No server-side MFA (`aal2`) enforcement for privileged roles; no JWT revocation/logout invalidation; 30s expiry leeway | **Remediated** | **Verified (`test_identity_authz.py`, `test_pentest_scenarios.py`)** |
| `SEC-006` | **Medium (6.8)** | `backend/.../application/payments/admin_service.py`, `api/v1/admin_policies.py`, `investigator_repo.py` | Scattered authz; `activate_policy` SoD bypass on `RETIRED` policy; missing `Idempotency-Key` on `PUT` policy; self-approval gap on AI drafts | **Remediated** | **Verified (`test_identity_authz.py`, `test_authz.py`)** |
| `SEC-007` | **Medium (6.8)** | `backend/.../api/security.py`, `api/v1/internal_jobs.py` | Post-auth-only rate limiting; unthrottled unknown-`kid` JWKS fetch DoS; replayable `/internal/jobs/tick` HMAC signatures | **Remediated** | **Verified (`test_api_hardening.py`, `test_internal_tick.py`)** |
| `SEC-008` | **Medium (6.5)** | `supabase/migrations/20261204152215_rls_and_grants.sql`, `trace_repo.py`, `holds_repo.py`, `consortium_repo.py` | Missing RLS on `models`/`request_nonces`/`app_config`; un-AAD-bound encryption; cross-bank `execute_trace` RRN ownership gap | **Remediated** | **Verified offline (`test_db_security.py`, `test_db_metadata.py`); live DB `NOT_RUN_ENV`** |
| `SEC-009` | **Medium (6.5)** | `backend/` evidence handling (missing) | No evidence file upload validation, quarantine lifecycle, malware scanner port, safe parsing, or authorised download endpoint | **Remediated** | **Verified (`test_evidence_files.py`, `test_evidence_domain.py`)** |
| `SEC-010` | **Medium (6.3)** | `ai/investigator/graph.py`, `llm.py`, `safety.py`, `rag/retrieval.py` | `graph.py` returns draft even when `validation_passed=False`; unescaped `question` in narrative; narrow injection regexes | **Remediated** | **Verified (`test_investigator_security.py`)** |
| `SEC-011` | **Medium (6.1)** | `web/package.json`, `.github/workflows/ci.yml`, `holds.py`, `webhook.py` | 6 `npm audit` vulns (`tinypool`/`vitest`/`postcss`/`zod`/`next`); Gitleaks 9 matches; CSV formula injection; webhook redirects | **Partially Remediated** | **Gitleaks/CSV/webhook PASS; `web` major-bump CVEs triaged (`PRODUCTION_SECURITY_CHECKLIST.md`)** |
| `SEC-012` | **Low (3.7)** | `backend/src/prahari/core/logging.py`, `backend/Dockerfile`, `docker-compose.yml` | PII log redactor omits JWT/Bearer/API-key patterns; container missing hardened runtime flags; live DB RLS tests not yet run locally | **Remediated (Docs/Code)** | **Logging verified (`test_audit_privacy.py`); Docker/DB runtime `NOT_RUN_ENV`** |

---

## Detailed Findings

### SEC-001 — Cross-Tenant & Platform Privilege Escalation via Membership and API-Client Issuance
- **Affected Component:** `backend/src/prahari/api/v1/admin_auth.py` (`upsert_membership`, `create_api_client`), `backend/src/prahari/api/schemas/admin.py` (`UpsertMembershipRequest`, `CreateApiClientRequest`)
- **Vulnerability Description:** `POST /v1/admin/memberships` requires `Permission.ADMIN_USERS` (held by `BANK_ADMIN` and `PLATFORM_ADMIN`), and allows assigning any `Role` enum value — including `PLATFORM_ADMIN` and `CONSORTIUM_OPERATOR` — within `principal.tenant_id`. Similarly, `POST /v1/admin/api-clients` requires `Permission.ADMIN_API_CLIENTS` and validates scopes only against `ALL_MACHINE_SCOPES`, allowing a `BANK_ADMIN` to issue a machine API key with `admin:tenants`, `admin:risk_feeds`, `consortium:operate`, `holds:approve`, and `reports:export_str`.
- **Attack Scenario:** A compromised or malicious `BANK_ADMIN` of Bank A (`PRBA`) calls `POST /v1/admin/memberships` assigning themselves `PLATFORM_ADMIN` (or creates a machine API key with `admin:tenants`, `admin:risk_feeds`, `consortium:operate`). On the next request, `principal.permissions` includes `ADMIN_TENANTS`, `ADMIN_RISK_FEEDS`, and `CONSORTIUM_OPERATE`, granting full platform control and cross-consortium access.
- **Preconditions:** Valid credentials for a `BANK_ADMIN` user in any bank tenant.
- **Impact:** Complete platform compromise, cross-tenant manipulation of risk feeds and consortium clusters, and bypass of bank-level separation of duties.
- **Severity:** **Critical — CVSS 9.1** (`AV:N/AC:L/PR:H/UI:N/S:C/C:H/I:H/A:H`, scope changed across tenant/platform boundary).
- **Evidence:** `backend/src/prahari/api/v1/admin_auth.py:60-99, 157-192`; `backend/src/prahari/domain/authz.py:105-141, 175-181`.
- **Recommended Remediation:** Enforce central authorization rules: (1) Only `PLATFORM_ADMIN` (in `TenantKind.PLATFORM` tenant) may grant `PLATFORM_ADMIN`, `CONSORTIUM_OPERATOR`, or `ADMIN_*` cross-platform scopes; (2) `BANK_ADMIN` may only assign bank roles (`ANALYST`, `NODAL_OFFICER`, `COMPLIANCE_OFFICER`, `BANK_ADMIN`, `AUDITOR`) and cannot grant roles to themselves or assign both `NODAL_OFFICER` and `COMPLIANCE_OFFICER` to the same user; (3) Machine client scopes must be a strict subset of scopes permitted for the principal's tenant kind and role authority (excluding human-only approval/STR permissions unless explicitly allowed).
- **Implementation Status:** Open (planned Milestone 1).
- **Verification Status:** Confirmed by static inspection; negative test to be added in Milestone 1.

### SEC-002 — Global Model Registry Hijack by Bank Administrators & Missing RLS on `prahari.models`
- **Affected Component:** `backend/src/prahari/domain/authz.py:113`, `backend/src/prahari/api/v1/admin_models.py`, `backend/src/prahari/adapters/db/repositories/payments_repo.py:806-860`, `supabase/migrations/20261204152215_rls_and_grants.sql`
- **Vulnerability Description:** `prahari.models` is a platform-wide table (`models_one_champion` unique per `kind` globally) with no `tenant_id` and no RLS policy enabled. However, `Role.BANK_ADMIN` is granted `Permission.ADMIN_MODELS`, and `admin_models.py` executes `register_model` and `promote_model` inside `platform_tx()`.
- **Attack Scenario:** A `BANK_ADMIN` in Bank A registers a poisoned or biased model (`POST /v1/admin/models`) and promotes it (`POST /v1/admin/models/{id}:promote`), retiring the platform `CHAMPION` model and affecting scoring across all tenants.
- **Preconditions:** Authenticated `BANK_ADMIN` in any tenant.
- **Impact:** Platform-wide integrity compromise of fraud-scoring metadata and cross-tenant impact.
- **Severity:** **High — CVSS 8.2** (`AV:N/AC:L/PR:H/UI:N/S:C/C:N/I:H/A:L`).
- **Evidence:** `backend/src/prahari/domain/authz.py:113`; `backend/src/prahari/adapters/db/repositories/payments_repo.py:838-860`; `supabase/migrations/20261204152140_decisions_policies_models.sql:97-112`.
- **Recommended Remediation:** Restrict model registration/promotion mutations (`POST /v1/admin/models`, `:promote`) to `PLATFORM_ADMIN` in `TenantKind.PLATFORM` (allowing `BANK_ADMIN` read-only visibility at most), enforce maker-checker (`created_by != approved_by`) or `PLATFORM_ADMIN` scope check, validate `artifact_uri` (no arbitrary remote/file traversal URLs) and `artifact_sha256` format, and enable RLS on `prahari.models` via a new migration.
- **Implementation Status:** Open (planned Milestones 1 & 2).
- **Verification Status:** Confirmed by static inspection.

### SEC-003 — Frontend Token Exposure in JSON, Missing CSP/Security Headers, CSRF & Unauthenticated Artifact Route
- **Affected Component:** `web/src/app/api/auth/session/route.ts`, `web/src/lib/auth/auth-context.tsx`, `web/next.config.ts`, `web/src/app/api/ai-artifacts/route.ts`
- **Vulnerability Description:** (a) `/api/auth/session` `GET` and `POST` serialize the `prahari_access_token` JWT in the JSON response, and `auth-context.tsx` keeps it in client JS memory for direct browser-to-FastAPI calls, nullifying `HttpOnly` cookie isolation against XSS. (b) `web/next.config.ts` lacks `Content-Security-Policy` and security response headers. (c) `/api/auth/session` mutating handlers (`POST`, `PATCH`, `DELETE`) lack CSRF Origin/Referer checks. (d) `/api/ai-artifacts` serves JSON artifacts with zero session verification.
- **Attack Scenario:** (1) Any XSS or malicious browser extension/script reads `access_token` from `/api/auth/session` or React state and exfiltrates the bearer token. (2) A malicious third-party site triggers a cross-origin form/fetch `DELETE /api/auth/session` to force-logout an analyst.
- **Preconditions:** Authenticated browser session on the frontend.
- **Impact:** Session hijacking if XSS occurs; CSRF logout; missing defense-in-depth headers.
- **Severity:** **High — CVSS 8.1** (`AV:N/AC:L/PR:N/UI:R/S:U/C:H/I:H/A:N`).
- **Evidence:** `web/src/app/api/auth/session/route.ts:38-150`; `web/src/lib/auth/auth-context.tsx:88-105`; `web/next.config.ts:1-14`; `web/src/app/api/ai-artifacts/route.ts:1-7`.
- **Recommended Remediation:** Implement a server-side authenticated BFF proxy (`/api/proxy/[...path]`) that reads `prahari_access_token` solely from the `HttpOnly` cookie on the Next.js server; stop returning `access_token` from `/api/auth/session` `GET`/`POST`; add `Origin`/`Host` CSRF validation on all Next.js mutating routes (`POST`/`PATCH`/`DELETE`); require authenticated session on `/api/ai-artifacts`; configure strict CSP and security headers in `web/next.config.ts`.
- **Implementation Status:** Open (planned Milestone 3).
- **Verification Status:** Confirmed by static inspection.

### SEC-004 — Unsafe Pickle Deserialization (`CWE-502`) in Part 2 ML Model & Calibrator Loaders
- **Affected Component:** `ai/models/payer/model.py:106`, `ai/models/mule/model.py:99`, `ai/calibration/calibrator.py:50`
- **Vulnerability Description:** `PayerLightGBMModel.load`, `MuleXGBoostModel.load`, and `ProbabilityCalibrator.load` call `pickle.load(fh)` with `# noqa: S301`, and `expected_sha256` defaults to `None`.
- **Attack Scenario:** If an attacker tampers with a `.pkl` artifact path or loads a manifest without a verified checksum, `pickle.load` executes arbitrary Python code upon deserialization.
- **Preconditions:** Ability to supply or modify a model/calibrator artifact loaded by the inference pipeline.
- **Impact:** Arbitrary code execution in the ML worker/API process.
- **Severity:** **High — CVSS 7.8** (`AV:L/AC:L/PR:L/UI:N/S:U/C:H/I:H/A:H`).
- **Evidence:** `ai/models/payer/model.py:99-110`; `ai/models/mule/model.py:92-103`; `ai/calibration/calibrator.py:44-54`; Bandit output (`B301`/`B403`).
- **Recommended Remediation:** Require mandatory SHA-256 verification and safe non-pickle serialization (JSON/UBJ/ONNX for models and JSON parameters for isotonic/sigmoid calibrators), defaulting `prefer_onnx=True` and restricting/removing unsafe `pickle.load` in production inference loaders (with strict `RestrictedUnpickler` or JSON migration + `require_checksum=True`).
- **Implementation Status:** Open (planned Milestone 5).
- **Verification Status:** Confirmed by Bandit SAST and code inspection.

### SEC-005 — Missing Server-Side MFA (`aal2`) Enforcement & JWT Session Revocation
- **Affected Component:** `backend/src/prahari/api/security.py:140-208`, `backend/src/prahari/settings.py`, `backend/src/prahari/api/v1/admin_auth.py`
- **Vulnerability Description:** `JwksVerifier.verify()` does not check the JWT `aal` claim (`aal2`) for privileged roles (`PLATFORM_ADMIN`, `BANK_ADMIN`, `NODAL_OFFICER`, `COMPLIANCE_OFFICER`, `CONSORTIUM_OPERATOR`) when MFA enforcement is enabled. There is also no backend logout/session revocation (`jti` or `revoked_before`) mechanism to invalidate a compromised non-expired JWT, and `_JWT_LEEWAY_SECONDS = 30` extends expired token validity.
- **Attack Scenario:** An attacker who steals an analyst/admin password without completing TOTP MFA (or obtains a JWT prior to user logout) continues calling privileged endpoints until JWT `exp`.
- **Preconditions:** Compromised password or stolen JWT before expiry.
- **Impact:** Unauthorized privileged approvals, policy updates, or STR exports.
- **Severity:** **High — CVSS 7.5** (`AV:N/AC:H/PR:L/UI:N/S:U/C:H/I:H/A:N`).
- **Evidence:** `backend/src/prahari/api/security.py:43, 140-208`.
- **Recommended Remediation:** Add configurable `REQUIRE_PRIVILEGED_MFA` (enabled by default in `prod`, testable in all envs) requiring `aal == "aal2"` for privileged roles/actions; add `POST /v1/auth/logout` + server-side token/session revocation store (`jti` / user `revoked_at`) checked during `_authenticate_human`; tighten `_JWT_LEEWAY_SECONDS` (e.g. `5`s max).
- **Implementation Status:** Open (planned Milestone 1).
- **Verification Status:** Confirmed by code inspection.

### SEC-006 — Scattered Authorization, Policy `RETIRED` Activation Bypass & Missing Idempotency / Self-Review Guards
- **Affected Component:** `backend/src/prahari/application/payments/admin_service.py:300-323`, `backend/src/prahari/api/v1/admin_policies.py:68-83`, `backend/src/prahari/adapters/db/repositories/investigator_repo.py:353-404`, `backend/src/prahari/api/security.py`
- **Vulnerability Description:** (a) No central `authorize(actor, action, resource, context)` policy layer exists. (b) `PolicyAdminService.activate_policy` bypasses `approved_by is not None` when `pol.status is PolicyStatus.RETIRED`, silently setting `approved_by = activator_id`. (c) `PUT /v1/admin/policies/{version}` does not use `run_idempotent`. (d) `review_draft` allows a user who created an AI draft to approve their own draft if they hold `INVESTIGATOR_REVIEW_DRAFT`.
- **Attack Scenario:** An admin reactivates a previously retired policy without simulation or dual approval, or an officer approves their own AI draft.
- **Preconditions:** Valid credentials for `BANK_ADMIN` or `NODAL_OFFICER`/`COMPLIANCE_OFFICER`.
- **Impact:** Bypass of maker-checker governance controls.
- **Severity:** **Medium — CVSS 6.8** (`AV:N/AC:L/PR:H/UI:N/S:U/C:N/I:H/A:N`).
- **Evidence:** `admin_service.py:305-320`; `admin_policies.py:68-83`; `investigator_repo.py:353-388`.
- **Recommended Remediation:** Implement central `prahari.application.authz.authorize(...)` evaluating actor, role, permissions, tenant membership, resource tenant, ownership/assignment, state, and separation of duties; require explicit approval for any policy activation; add `run_idempotent` to `PUT /{version}`; enforce `created_by != f"user:{actor.user_id}"` on draft approval.
- **Implementation Status:** Open (planned Milestone 1).
- **Verification Status:** Confirmed by code inspection.

### SEC-007 — Post-Auth Rate Limiting, JWKS Refresh Amplification & Replayable Internal Tick
- **Affected Component:** `backend/src/prahari/api/security.py:121-139, 432-477`, `backend/src/prahari/api/v1/internal_jobs.py:47-74`
- **Vulnerability Description:** (a) Rate limiting executes after JWT/API-key verification, allowing unauthenticated floods to trigger DB lookups and JWKS fetches. (b) `JwksVerifier._get_key` fetches `effective_jwks_url` on every unknown `kid` with no cooldown. (c) `/internal/jobs/tick` verifies `X-Tick-Timestamp` + `X-Tick-Signature` without recording seen signatures/nonces, allowing replay within ±300s.
- **Attack Scenario:** An unauthenticated client sends concurrent requests with random `kid` JWT headers, triggering continuous outbound JWKS HTTP requests and exhausting connection pools/Supabase Auth.
- **Preconditions:** Network reachability to API endpoints.
- **Impact:** Resource exhaustion / Denial of Service.
- **Severity:** **Medium — CVSS 6.8** (`AV:N/AC:L/PR:N/UI:N/S:U/C:N/I:N/A:H`).
- **Evidence:** `backend/src/prahari/api/security.py:121-139, 446-477`; `backend/src/prahari/api/v1/internal_jobs.py:47-74`.
- **Recommended Remediation:** Add pre-auth IP-based GCRA rate limiting in `current_principal` (plus strict limits on `/v1/graph/*`, `/v1/investigator/*`, `/v1/reports/*`); enforce a 30s cooldown on unknown-`kid` JWKS refreshes; add replay protection (nonce/timestamp-signature deduplication) on `/internal/jobs/tick`.
- **Implementation Status:** Open (planned Milestones 1 & 3).
- **Verification Status:** Confirmed by code inspection.

### SEC-008 — Database RLS Gaps, Un-AAD-Bound Encryption & Cross-Bank Trace Seed RRN Ownership
- **Affected Component:** `supabase/migrations/20261204152215_rls_and_grants.sql`, `backend/src/prahari/adapters/db/repositories/trace_repo.py:126, 213-224`, `holds_repo.py:359`, `consortium_repo.py:53-65`
- **Vulnerability Description:** (a) `prahari.models`, `prahari.request_nonces`, and `prahari.app_config` do not have RLS enabled. (b) `complaints.narrative_enc` and `hold_explanations.text_enc` are encrypted with `AesGcmKeyring` without `aad=str(tenant_id).encode()`. (c) `execute_trace` trusts `comp.txn_rrns` supplied in a complaint without verifying that at least one seed transaction belongs to the requesting tenant/customer, potentially allowing Bank A to trigger cross-bank traces on arbitrary RRNs. (d) `consortium_repo.share_signal` writes `consortium_signals` under `app.scope='consortium'` rather than enforcing `reporting_tenant_id = current_tenant()`.
- **Attack Scenario:** Bank A submits `POST /v1/complaints` containing an RRN belonging to a Bank B payment and obtains `trace_recommendations` / summary insights about downstream Bank B accounts.
- **Preconditions:** Authenticated `COMPLAINTS_WRITE` user in Bank A knowing or guessing a target RRN.
- **Impact:** Cross-tenant financial metadata exposure and unauthorized trace recommendations.
- **Severity:** **Medium — CVSS 6.5** (`AV:N/AC:L/PR:L/UI:N/S:U/C:H/I:N/A:N`).
- **Evidence:** `supabase/migrations/20261204152215_rls_and_grants.sql`; `trace_repo.py:126, 213-234`; `holds_repo.py:359`.
- **Recommended Remediation:** Add a new migration enabling `FORCE ROW LEVEL SECURITY` on `models`, `request_nonces`, and `app_config` (and binding `consortium_signals` inserts to `reporting_tenant_id = prahari.current_tenant()`); bind `aad=tenant_id` on all `AesGcmKeyring` encrypt/decrypt calls (with backwards-compatible fallback only if needed for existing rows); validate seed RRNs in `create_complaint`/`execute_trace` belong to the complaining tenant/customer.
- **Implementation Status:** Open (planned Milestones 2 & 6).
- **Verification Status:** Confirmed by code inspection.

### SEC-009 — Missing Evidence File Upload, Quarantine, Malware Scanning & Download Access Control
- **Affected Component:** `backend/src/prahari/api/v1/`, `backend/src/prahari/adapters/`
- **Vulnerability Description:** Complaints, hold explanations, and LEA instructions reference `document_refs` as arbitrary strings, with no actual file upload validation, magic-byte inspection, quarantine state machine (`UPLOADED -> QUARANTINED -> SCANNING -> APPROVED / REJECTED`), malware scanner integration, safe document parser, or authorised download endpoint.
- **Attack Scenario:** Operators cannot safely attach, quarantine, scan, verify SHA-256 integrity, or download investigation evidence without risking unvalidated arbitrary file handling or path traversal.
- **Preconditions:** Investigation workflow requiring evidence file attachment.
- **Impact:** Uncontrolled evidence integrity and potential malicious file handling if added ad hoc.
- **Severity:** **Medium — CVSS 6.5** (`AV:N/AC:L/PR:L/UI:N/S:U/C:L/I:H/A:N`).
- **Evidence:** `backend/src/prahari/api/schemas/holds.py:64, 88`; directory listing of `backend/src/prahari/adapters/storage/__init__.py` (empty placeholder).
- **Recommended Remediation:** Implement a hexagonal `EvidenceStoragePort` + `MalwareScannerPort` (with fail-closed quarantine lifecycle `UPLOADED -> QUARANTINED -> SCANNING -> APPROVED / REJECTED`, magic-byte + MIME verification, filename sanitization, SHA-256 hashing, restricted text extraction, and tenant-scoped authorised download endpoints).
- **Implementation Status:** Open (planned Milestone 4).
- **Verification Status:** Confirmed by repository inspection.

### SEC-010 — AI Investigator Returns Unvalidated Output on Validation Failure & Unsanitized Inquiry Context
- **Affected Component:** `ai/investigator/graph.py:263-312`, `ai/investigator/llm.py:170`, `ai/investigator/safety.py`, `ai/rag/retrieval.py`
- **Vulnerability Description:** `_node_validate` computes `validation_errors` and sets `validation_passed=False`, but `run()` still returns the unvalidated `narrative_markdown` and `executive_summary` (which from `OpenAICompatibleLLMProvider` could include hallucinated `EV:` IDs or forbidden action claims). Additionally, `llm.py:170` embeds raw `question[:300]` directly into markdown without `wrap_untrusted_text` or tag escaping, and `safety.py` injection checks miss obfuscated/Unicode/synonym payloads.
- **Attack Scenario:** Indirect prompt injection via case notes or external LLM hallucination causes `OpenAICompatibleLLMProvider` to output `"account freeze executed"` or fabricated `EV:TXN:...` IDs, which `graph.py` returns to the UI caller despite `validation_passed=False`.
- **Preconditions:** External LLM enabled or adversarial text in case notes/question.
- **Impact:** Misleading analyst narrative, hallucinated regulatory/evidence claims, or markdown injection.
- **Severity:** **Medium — CVSS 6.3** (`AV:N/AC:L/PR:L/UI:R/S:U/C:N/I:H/A:N`).
- **Evidence:** `ai/investigator/graph.py:263-312`; `ai/investigator/llm.py:170, 271-283`; `ai/investigator/safety.py:7-28`.
- **Recommended Remediation:** When `validation_errors` is non-empty, fail closed by replacing/sanitizing the output with a safe deterministic fallback or raising a validation failure (never returning unvalidated external LLM prose as valid); wrap `question` via `wrap_untrusted_text`; expand normalization & injection detection (NFKC normalization, zero-width stripping, expanded patterns).
- **Implementation Status:** Open (planned Milestone 5).
- **Verification Status:** Confirmed by code inspection.

### SEC-011 — Frontend Dependency Vulnerabilities, Gitleaks CI Failure, CSV Injection & Webhook Redirects
- **Affected Component:** `web/package.json`, `web/package-lock.json`, `.gitleaks.toml` (missing), `backend/src/prahari/api/v1/holds.py:426-460`, `backend/src/prahari/adapters/notify/webhook.py:150`
- **Vulnerability Description:** (a) `npm audit` reports 6 vulnerabilities: `tinypool` (Critical), `vitest` (Critical), `postcss` (High), `zod` (High), `next` (Moderate), `@vitest/mocker` (Moderate). (b) `gitleaks detect` fails with 9 false positives on `idempotency_key` in `test_consortium.py` and `.secrets.baseline`. (c) CSV exports in `holds.py` lack formula-injection neutralization (`=`, `+`, `-`, `@`). (d) `WebhookSender` does not explicitly pass `follow_redirects=False` to `httpx.AsyncClient` and does not prevent DNS rebinding between pre-flight check and connection.
- **Attack Scenario:** (1) Crafted `zod` input triggers memory exhaustion; (2) Outbound webhook target responds with `302 -> http://169.254.169.254/` or rebinds DNS; (3) CSV export opened in spreadsheet executes formula.
- **Preconditions:** Unpatched npm dependencies / malicious webhook target / crafted string in CSV.
- **Impact:** DoS, SSRF bypass, client spreadsheet formula execution, CI blocking.
- **Severity:** **Medium — CVSS 6.1** (`AV:N/AC:H/PR:N/UI:R/S:U/C:L/I:L/A:H`).
- **Evidence:** `C:\Windows\Temp\npm_audit.json`, `gitleaks detect` exit code 1, `holds.py:426-460`, `webhook.py:150`.
- **Recommended Remediation:** Upgrade/patch vulnerable npm packages (`zod`, `next`, `vitest`, `postcss`, `tinypool`) and verify `npm run check && npm run build`; add `.gitleaks.toml` allowlisting strictly verified `.secrets.baseline` & test idempotency strings; sanitize CSV cells & set `Content-Disposition`; set `follow_redirects=False` and IP-pinning/re-validation in `WebhookSender`.
- **Implementation Status:** Open (planned Milestones 3 & 7).
- **Verification Status:** Confirmed by `npm audit`, `gitleaks`, and code inspection.

### SEC-012 — Log Redaction Pattern Gaps & Container Hardening
- **Affected Component:** `backend/src/prahari/core/logging.py`, `backend/Dockerfile`, `docker-compose.yml`
- **Vulnerability Description:** `logging.py` `SENSITIVE_FIELD_NAMES` and `redact_text()` do not cover `access_token`, `refresh_token`, `jwt`, `bearer`, `cookie`, `signing_secret_b64`, `pan`, or JWT (`eyJ...`) / API key (`prk_...`) patterns. `docker-compose.yml` and `backend/Dockerfile` lack hardened runtime security flags (`no-new-privileges`, `cap_drop: ALL`, `read_only`, resource limits).
- **Attack Scenario:** Debug/error logging inadvertently captures an API key or JWT string, or a container compromise retains default capabilities.
- **Preconditions:** Token passed in logged structlog field or container runtime launch.
- **Impact:** Credential leakage in logs; reduced container defense-in-depth.
- **Severity:** **Low — CVSS 3.7** (`AV:L/AC:H/PR:H/UI:N/S:U/C:L/I:N/A:N`).
- **Evidence:** `backend/src/prahari/core/logging.py:18-75`; `backend/Dockerfile`; `docker-compose.yml`.
- **Recommended Remediation:** Expand `SENSITIVE_FIELD_NAMES` and `redact_text` regexes (`prk_(live|test)_...`, JWT `eyJ...`, PAN); harden `docker-compose.yml` and `backend/Dockerfile`.
- **Implementation Status:** Open (planned Milestones 6 & 7).
- **Verification Status:** Confirmed by code inspection.
