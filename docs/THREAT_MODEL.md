# PRAHARI — Comprehensive Threat Model (STRIDE & Attack Trees)

> **Version:** 2.0 (Part 4 Security Engineering — supersedes baseline `docs/security/threat-model.md`)
> **Primary Framework:** STRIDE + Attack Trees + Asset Classification
> **Scope:** Full-stack PRAHARI (Next.js UI, FastAPI Backend, Background Workers, PostgreSQL/Supabase, Redis, Graph/ML Scoring, RAG & LangGraph AI Investigator, Consortium Hub)

---

## 1. Asset Inventory & CIA Classification

| Asset ID | Asset | Description / Storage | C | I | A | Owner |
| --- | --- | --- | --- | --- | --- | --- |
| `AST-01` | Authentication credentials | Supabase passwords, TOTP seeds, machine API key secrets (`api_clients.signing_secret_enc`) | **Critical** | **Critical** | **High** | Identity / Platform |
| `AST-02` | Session & Bearer tokens | Supabase JWTs, `prahari_access_token` `HttpOnly` cookie, refresh tokens | **Critical** | **High** | **High** | Identity / Web BFF |
| `AST-03` | Customer PII identifiers | Encrypted names, mobiles, emails (`customers`, `trusted_contacts`), blind indexes (`*_bidx`) | **Critical** | **High** | **Medium** | Bank Tenant |
| `AST-04` | Account identifiers & balances | Encrypted account numbers, IFSC, VPAs, balances (`accounts`, `account_vpas`) | **Critical** | **Critical** | **High** | Bank Tenant |
| `AST-05` | Transaction & payment records | Partitioned `transactions`, `payment_decisions`, `feature_snapshot` | **High** | **Critical** | **Critical** | Bank Tenant |
| `AST-06` | Bank tenant configuration | `tenants`, `memberships`, `api_clients`, `policies` | **High** | **Critical** | **High** | Bank Admin / Platform |
| `AST-07` | Fraud complaints & traces | `complaints` (`narrative_enc`), `traces`, `trace_recommendations` | **High** | **Critical** | **High** | Bank Tenant / Network |
| `AST-08` | Investigation evidence & notes | `case_notes`, `hold_explanations`, uploaded evidence files + SHA-256 metadata | **High** | **Critical** | **High** | Bank Tenant |
| `AST-09` | Risk scores & model outputs | `payer_score`, `payee_score`, `mule_scores`, `shadow_scores` | **Medium** | **Critical** | **High** | Scoring / ML |
| `AST-10` | Policy DSL rules | Versioned YAML + `policies` table (`DRAFT`, `PENDING_APPROVAL`, `ACTIVE`) | **Medium** | **Critical** | **High** | Bank Admin (Maker-Checker) |
| `AST-11` | Hold & STR approval records | `holds`, `hold_events`, `str_reports`, `ncrp_reports` | **High** | **Critical** | **High** | Nodal / Compliance Officer |
| `AST-12` | Consortium pseudonyms | Keyed HMAC-SHA256 `net_id`s (`consortium_identifiers`, `consortium_signals`, `consortium_clusters`) | **High** | **High** | **Medium** | Consortium Hub |
| `AST-13` | AI prompts, drafts & RAG corpus | `ai_drafts`, investigator prompts, retrieved policy chunks | **High** | **High** | **Medium** | AI Investigator |
| `AST-14` | ML model artifacts & manifests | `ai/artifacts/models/*`, `calibrators/*`, `manifests/*`, `prahari.models` | **Medium** | **Critical** | **High** | Platform ML |
| `AST-15` | Cryptographic & API keys | `PII_ENCRYPTION_KEYS`, `BLIND_INDEX_KEY`, `CONSORTIUM_HMAC_KEYS`, `API_KEY_PEPPER`, `TICK_SECRET` | **Critical** | **Critical** | **High** | Infrastructure / Secrets |
| `AST-16` | Append-only audit logs | `audit_log` (SHA-256 hash chain), `payment_events`, `hold_events`, `case_events` | **High** | **Critical** | **High** | Compliance / Audit |
| `AST-17` | Database backups & snapshots | Postgres dumps / Supabase snapshots | **Critical** | **Critical** | **Critical** | Platform Ops |

---

## 2. Trust Boundaries & Data-Flow Diagram

Trust boundaries inspected across the system:
- **TB-1 (Browser ↔ Next.js Frontend):** Untrusted client; browser DOM, JS memory, URL params, local cookies.
- **TB-2 (Next.js Server/BFF ↔ FastAPI Backend):** Server-to-server boundary over TLS; CORS boundary for direct browser requests.
- **TB-3 (External Machine Clients ↔ FastAPI Backend):** Bank core/payment switch callers using `prk_*` key + HMAC-SHA256 canonical request signatures.
- **TB-4 (FastAPI API ↔ PostgreSQL / Redis):** Least-privilege `prahari_api` role with transaction-scoped `app.tenant_id` + `FORCE ROW LEVEL SECURITY`.
- **TB-5 (FastAPI API ↔ Background Workers):** Transactional `outbox` and `jobs` table (`prahari_worker` role, `network_tx` / `consortium_tx`).
- **TB-6 (Backend/AI ↔ External LLM Provider):** Minimized/redacted evidence prompt boundary; untrusted model output.
- **TB-7 (ML Training/Artifacts ↔ Inference Runtime):** Integrity-checked manifests and model artifacts.
- **TB-8 (Tenant A ↔ Tenant B ↔ Consortium Hub):** Strict per-tenant isolation; consortium sharing limited to keyed HMAC `net_id`s.
- **TB-9 (Uploaded Evidence Files ↔ Internal Parsers/Storage):** Untrusted binary input quarantined and scanned before analyst/AI access.
- **TB-10 (Ordinary Analyst ↔ Approver ↔ Admin):** RBAC + ABAC + Separation of Duties (SoD).

```mermaid
flowchart LR
    U["User Browser (Untrusted)"] -->|TB-1: TLS + CSP + SameSite Cookie| WEB["Next.js App & BFF (/api/*)"]
    M["Bank Switch / Machine Client"] -->|TB-3: API Key + HMAC-SHA256 + Nonce| API["FastAPI Backend (prahari_api)"]
    WEB -->|TB-2: Server BFF Proxy + Bearer JWT| API
    API -->|TB-4: tenant_tx + FORCE RLS| PG[("Supabase PostgreSQL 17")]
    API -->|TB-4: GCRA + Features| RD[("Redis 7")]
    API -->|TB-5: Transactional Outbox / Jobs| WRK["Background Worker (prahari_worker)"]
    WRK -->|TB-4/TB-8: network_tx / consortium_tx| PG
    WRK -->|TB-6: SSRF-Guarded Webhook| EXT["External Bank Webhook"]
    API -->|TB-9: Quarantine + Scan + Hash| EV["Evidence Quarantine & Storage"]
    API -->|TB-6: Read-Only Bundle| AI["LangGraph AI Investigator"]
    AI -->|TB-6: Redacted Context / Output Validation| LLM["External LLM (Optional)"]
    AI -->|TB-7: Checksum-Verified ONNX/JSON| ML["ML Inference & Graph Scorer"]
    PG -->|TB-8: SECURITY DEFINER lookup| CON["Consortium Hub (PRHUB)"]
```

---

## 3. STRIDE Threat Analysis Matrix

| ID | STRIDE | Scenario | Affected Boundary / Component | Mitigation (Existing + Planned) | Owner |
| --- | --- | --- | --- | --- | --- |
| `T-01` | **S**poofing | Attacker forges JWT (`alg=none`, wrong `iss`/`aud`, `user_metadata.role`) to impersonate admin/analyst | TB-2 / `JwksVerifier` | `alg` allowlist (`RS256`, `ES256`), `iss`/`aud`/`exp`/`nbf` checks, roles from DB `memberships` only, `aal2` MFA for privileged roles (M1) | Identity |
| `T-02` | **S**poofing | Stolen API key replayed or used from attacker IP | TB-3 / `_authenticate_machine` | HMAC-SHA256 canonical request signature, ±300s timestamp window, `NonceStore` replay check, `allowed_ips` CIDR check | Identity |
| `T-03` | **S**poofing | Stolen browser JWT via XSS | TB-1 / `web/api/auth/session` | Remove `access_token` from `/api/auth/session` JSON, proxy via BFF, strict CSP, React auto-escaping (M3) | Frontend |
| `T-04` | **T**ampering | `BANK_ADMIN` assigns `PLATFORM_ADMIN` or mints omnipotent API key | TB-10 / `admin_auth.py` | Tenant-kind + role hierarchy & scope subset checks in central `authorize()` (M1) | Authz |
| `T-05` | **T**ampering | `BANK_ADMIN` overwrites global `CHAMPION` ML model | TB-7 / `admin_models.py` | Restrict `ADMIN_MODELS` mutations to `PLATFORM_ADMIN`, add RLS on `models` (M1, M2) | Platform ML |
| `T-06` | **T**ampering | Forged or self-approved simulated hold / policy / STR | TB-10 / `holds.py`, `admin_service.py` | Maker-checker `approved_by <> proposed_by` / `second_approved_by <> approved_by`, SQL `CHECK` constraints, fix `RETIRED` policy bypass (M1) | Authz |
| `T-07` | **T**ampering | Analyst tampers with `audit_log` or `payment_decisions.feature_snapshot` | TB-4 / Postgres triggers | `forbid_mutation()` triggers, `protect_decision_snapshot()`, `REVOKE UPDATE`, per-tenant SHA-256 hash chain | DB Sec |
| `T-08` | **T**ampering | Malicious pickled `.pkl` model artifact executes RCE on load | TB-7 / `ai/models/` | Eliminate `pickle.load` in runtime loaders; use ONNX/JSON + mandatory SHA-256 verification (M5) | AI Sec |
| `T-09` | **R**epudiation | Operator denies approving hold, exporting STR, or altering policy | TB-10 / `audit.py` | Mandatory `append_audit_entry` + `*_events` inside same DB transaction with actor, request_id, and hash chain | Audit |
| `T-10` | **I**nformation Disclosure | Cross-bank customer/case/hold/trace exposure (IDOR / BOLA) | TB-8 / All `/v1/*` routes | `tenant_tx(tenant_id)` + `FORCE ROW LEVEL SECURITY` + `404` cross-tenant semantics + seed RRN ownership check (M2) | DB / API |
| `T-11` | **I**nformation Disclosure | Analyst reads restricted/unassigned case or another tenant's evidence file | TB-10 / `cases.py`, evidence download | Central `authorize()` evaluating tenant, role, and restricted/assignee constraints; authorised evidence downloads (M1, M4) | Authz |
| `T-12` | **I**nformation Disclosure | Consortium brute-force / dictionary reversal of Indian mobile numbers | TB-8 / `consortium` | Server-held `CONSORTIUM_HMAC_KEYS` with `key_id`, raw PII regex rejection (`422`), `SECURITY DEFINER` lookup capped at 500 IDs | Privacy |
| `T-13` | **I**nformation Disclosure | External LLM / logs leak raw customer PII or secrets | TB-6 / `logging.py`, `llm.py` | Structlog PII+token redaction processor, AES-GCM at rest, RAG pre-filtering & minimized evidence context | Privacy / AI |
| `T-14` | **D**enial of Service | Unauthenticated JWT/API-key flood, unknown-`kid` JWKS amplification, expensive graph queries, tick replay | TB-2, TB-4 / `security.py`, `trace_repo.py` | Pre-auth IP rate limiting, JWKS refresh cooldown, graph depth `<=3` / 200 nodes / 400 edges cap, tick replay protection (M1, M3) | API Sec |
| `T-15` | **E**levation of Privilege | Prompt injection in complaint/evidence/PDF forces AI investigator to execute hold/freeze or leak cross-tenant docs | TB-6, TB-9 / `ai/investigator/` | Strictly read-only `READ_ONLY_TOOL_NAMES`, `wrap_untrusted_text`, RAG tenant pre-filter, fail-closed `validate_investigation_draft` (M5) | AI Sec |
| `T-16` | **E**levation of Privilege | Malicious file upload (disguised executable, XXE/SVG XSS, path traversal) | TB-9 / Evidence upload | Magic-byte + MIME check, UUID storage key, quarantine lifecycle, scanner port, `Content-Disposition: attachment` (M4) | File Sec |

---

## 4. Attack Trees (High-Risk Workflows)

### AT-1: Stealing Another Bank's Data
```
Goal: Read Bank B customer, case, hold, or trace data as Bank A user
├── [OR] Exploit IDOR on /v1/cases/{id}, /v1/holds/{id}, /v1/payments/{id}, /v1/evidence/{id}
│   └── Controls: Preventive (tenant_tx + FORCE RLS + 404); Detective (cross-tenant 404 anomaly log)
├── [OR] Escalate Bank A BANK_ADMIN -> PLATFORM_ADMIN via POST /v1/admin/memberships or api-clients
│   └── Controls: Preventive (SEC-001 fix: tenant-kind & role hierarchy check); Detective (audit_log alert on membership change)
├── [OR] File complaint in Bank A referencing Bank B's transaction RRN to trigger execute_trace
│   └── Controls: Preventive (SEC-008 fix: validate seed RRNs belong to complaining tenant); Detective (audit complaint + trace)
└── [OR] SQL Injection in search/filter/cursor parameters
    └── Controls: Preventive (SQLAlchemy Core bound params + HMAC-signed cursors); Detective (500/422 monitoring)
```

### AT-2: Obtaining Unauthorised Administrative Privileges
```
Goal: Gain PLATFORM_ADMIN or BANK_ADMIN capabilities
├── [OR] Spoof JWT user_metadata.role = "PLATFORM_ADMIN"
│   └── Controls: Preventive (roles queried strictly from prahari.memberships); Detective (JWT claim mismatch logging)
├── [OR] Self-assign higher role via POST /v1/admin/memberships (SEC-001)
│   └── Controls: Preventive (central authorize() blocks self-escalation & cross-tenant-kind role grants); Detective (CRITICAL alert)
├── [OR] Mint API client with over-privileged scopes via POST /v1/admin/api-clients (SEC-001)
│   └── Controls: Preventive (scope subset validation against issuer authority); Detective (audit_log)
└── [OR] Steal privileged JWT lacking MFA or after logout
    └── Controls: Preventive (aal2 MFA check + token revocation check); Detective (failed auth / IP anomaly alert)
```

### AT-3: Triggering an Unauthorised Simulated Hold Approval
```
Goal: Activate an ACCOUNT or AMOUNT debit hold without valid dual control
├── [OR] Proposer approves own hold or same officer performs both approvals
│   └── Controls: Preventive (domain/holds.py + SQL CHECK second_approved_by <> approved_by + SoD in authorize())
├── [OR] Race concurrent :approve / :second-approve requests
│   └── Controls: Preventive (optimistic version lock `version == expected_version` + Idempotency-Key + DB row lock)
├── [OR] Trick AI investigator via prompt injection into calling hold/freeze endpoint
│   └── Controls: Preventive (investigator client lacks holds:* scopes; AI registry has zero write tools; human review required)
└── [OR] Replay captured machine HMAC request
    └── Controls: Preventive (±300s skew + NonceStore unique constraint)
```

### AT-4: Manipulating the AI Investigator
```
Goal: Cause AI investigator to fabricate evidence, hide fraud, or execute write actions
├── [OR] Indirect prompt injection in complaint narrative / case_notes / uploaded document text
│   └── Controls: Preventive (wrap_untrusted_text + expanded normalization/injection scanner + fail-closed validation); Detective (injection_attempts_detected logged & surfaced)
├── [OR] Cross-tenant RAG document retrieval
│   └── Controls: Preventive (metadata pre-filtering BEFORE scoring in InMemoryHybridRagStore); Detective (RAG scope audit)
├── [OR] Hallucinate EV:<KIND>:<id> or alter INR amounts
│   └── Controls: Preventive (validate_investigation_draft + backend 422 unknown_evidence); Recovery (deterministic grounded fallback)
└── [OR] Trigger unauthorized tool call (e.g. approve_hold)
    └── Controls: Preventive (READ_ONLY_TOOL_NAMES allowlist raising ToolPermissionError); Detective (CRITICAL AI policy violation alert)
```

### AT-5: Extracting Consortium Intelligence
```
Goal: Reverse pseudonymous net_ids or infer Bank B customer identities
├── [OR] Submit raw mobile/VPA/account in /v1/consortium/signals or /lookup
│   └── Controls: Preventive (ConsortiumSchema rejects raw PII formats with 422)
├── [OR] Brute-force 10-digit Indian mobile numbers via /v1/consortium/lookup
│   └── Controls: Preventive (server-side keyed HMAC-SHA256 ConsortiumHasher + 500-ID batch cap + rate limit + CONSORTIUM_LOOKUP scope); Detective (lookup volume alert)
└── [OR] Directly query consortium tables from prahari_api
    └── Controls: Preventive (RLS hub_access restricts tables to consortium/network/platform scope; banks use SECURITY DEFINER consortium_lookup)
```

### AT-6: Manipulating an Investigation Outcome or Policy
```
Goal: Suppress an alert, close a case fraudulently, or weaken active risk policy
├── [OR] Activate RETIRED/unapproved policy without maker-checker (SEC-006)
│   └── Controls: Preventive (require simulation + distinct approver for all activations); Detective (policy audit_log)
├── [OR] Modify completed hold/decision/STR or rewrite audit_log
│   └── Controls: Preventive (append-only triggers + SQL CHECK approved_by <> created_by + SHA-256 hash chain); Recovery (verify_audit_chain)
└── [OR] Tamper with ML model registry CHAMPION (SEC-002)
    └── Controls: Preventive (restrict ADMIN_MODELS to PLATFORM_ADMIN + RLS + SHA-256 artifact checks); Recovery (rollback to pinned model manifest)
```
