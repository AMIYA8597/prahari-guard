# PRAHARI — Security Policy & Architecture Overview

## 1. Mandatory Product & Simulation Scope

PRAHARI is a controlled research and demonstration platform for AI-assisted APP scam prevention, mule account detection, golden-hour fund tracing, and simulated RBI SOP debit-hold workflows.

It **must not claim** to connect to real bank core accounts, execute real UPI/IMPS/NEFT/RTGS payments, freeze real customer accounts, transfer or reverse real funds, issue legally binding regulatory orders, or consume live interbank consortium feeds without separate formal integrations and regulatory authorisation. All payment holds, trace propagation recommendations, STR/NCRP report exports, and AI investigation drafts operate solely on synthetic data and simulated workflows.

## 2. Core Security Architecture

- **Backend (`backend/`)**: Python 3.12 + FastAPI + SQLAlchemy 2.0 Core (`asyncpg`). Authentication verifies Supabase Auth JWTs (JWKS asymmetric keys preferred; HS256 secret fallback in test/configured envs) with explicit `iss`, `aud`, `exp`, `nbf`, `alg` allowlisting, 5-second expiry leeway, server-side revocation (`TokenRevocationStore`), `aal2` MFA enforcement for privileged roles in production (`REQUIRE_PRIVILEGED_MFA`), and HMAC-SHA256 machine API clients with constant-time comparison and Postgres/Redis nonce replay protection.
- **Authorization (`backend/src/prahari/application/authz.py`, `domain/authz.py`)**: Centralized `authorize(actor, action, resource, context)` policy service layered on top of route-level `require(Permission.*)` dependencies. Cross-tenant resource access fails closed with `404 Not Found`. Separation of duties forbids self-approval on AI drafts, policies, STRs, evidence reviews, and hold approvals, and forbids combining `NODAL_OFFICER` and `COMPLIANCE_OFFICER` roles.
- **Database (`supabase/migrations/`)**: PostgreSQL 17 with `FORCE ROW LEVEL SECURITY` on all tenant-scoped tables, `models`, `request_nonces`, `app_config`, `evidence_files`, `traces`, `consortium_*`, and `audit_log`. Every tenant request runs inside `tenant_tx()` setting transaction-local `app.tenant_id`. Sensitive PII is encrypted at rest using `AesGcmKeyring` (`k1:...`) with tenant AAD binding where applicable and HMAC-SHA256 blind indexes.
- **Frontend (`web/`)**: Next.js 15 App Router with an authenticated BFF session model (`/api/auth/session`, `/api/proxy/[...path]`), `HttpOnly` SameSite cookies without returning JWTs to browser JavaScript, same-origin CSRF origin/referer verification (`verifySameOriginCsrf`), strict CSP & HTTP security headers (`next.config.ts`), and server-gated `/api/ai-artifacts`.
- **Evidence Quarantine (`backend/.../domain/evidence.py`, `adapters/storage/local_evidence.py`)**: Strict filename sanitization (no path traversal), magic-byte + UTF-8 content sniffing rejecting executables/scripts/SVGs/archives, isolated quarantine directory separate from approved blobs, fail-closed `FailClosedMalwareScanner` (holds files `QUARANTINED` when ClamAV binary is unavailable rather than auto-approving), SHA-256 verification, and maker-checker manual review.
- **AI & ML (`ai/`)**: Read-only `InvestigatorToolRegistry` with mandatory `EV:` citation grounding, Unicode NFKC + zero-width normalization (`ai/investigator/safety.py`), fail-closed suppression when `validate_investigation_draft` fails (`ai/investigator/graph.py`), and JSON/ONNX/XGBoost-JSON model & calibrator artifacts with mandatory SHA-256 checksum enforcement and zero `pickle.load`.

## 3. Reporting Vulnerabilities & Security Contacts

Report suspected security vulnerabilities privately to the repository security owner prior to public disclosure, including reproduction steps, affected endpoint/module, and tenant-isolation impact. Do not test against shared remote environments or commit credentials, tokens, or real customer data.

## 4. Security Documentation Map

- Implementation Status: [docs/SECURITY_IMPLEMENTATION_STATUS.md](docs/SECURITY_IMPLEMENTATION_STATUS.md)
- Findings Register: [docs/SECURITY_FINDINGS.md](docs/SECURITY_FINDINGS.md)
- Threat Model: [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md)
- Authorization Matrix: [docs/AUTHORIZATION_MATRIX.md](docs/AUTHORIZATION_MATRIX.md)
- Database Security: [docs/DATABASE_SECURITY.md](docs/DATABASE_SECURITY.md)
- AI Security: [docs/AI_SECURITY.md](docs/AI_SECURITY.md)
- Data Classification & Retention: [docs/DATA_CLASSIFICATION.md](docs/DATA_CLASSIFICATION.md), [docs/DATA_RETENTION_POLICY.md](docs/DATA_RETENTION_POLICY.md)
- Secrets & Incident Response: [docs/SECRETS_MANAGEMENT.md](docs/SECRETS_MANAGEMENT.md), [docs/INCIDENT_RESPONSE.md](docs/INCIDENT_RESPONSE.md)
- Penetration Test Report & Checklist: [docs/PENETRATION_TEST_REPORT.md](docs/PENETRATION_TEST_REPORT.md), [docs/PRODUCTION_SECURITY_CHECKLIST.md](docs/PRODUCTION_SECURITY_CHECKLIST.md)
