# PRAHARI — Feature Implementation Matrix (Milestone 0 Baseline)

| Area | Feature | Part 1 (Backend/DB) | Part 2 (AI/ML) | Part 3 (Frontend/BFF) | Part 4 (Security) | Overall Status |
| --- | --- | --- | --- | --- | --- | --- |
| Auth | Supabase JWKS / HS256 JWT + `memberships` RBAC | Implemented | N/A | Implemented (BFF cookies) | Token revocation + rate limit | **Implemented** |
| Auth | Local HTTP Playwright E2E Session & Sign-in | Simulated test server | N/A | Token reuse & `secure: isProd` issue | JTI/logout blocks static token | **Partially implemented** |
| Auth | Machine HMAC API key + replay guard | Implemented | N/A | N/A (server-to-server) | Timestamp/nonce window | **Implemented** |
| Payer Scoring | `POST /v1/payments/score` YAML baseline | Implemented (`p95 < 30ms`) | N/A | Implemented (`/dashboard/payments`) | Validation + audit/outbox | **Implemented** |
| Payer Scoring | ONNX LightGBM + SHAP scoring integration | Port only (`model_deps=None`) | Implemented (`LocalPayerRiskProvider`) | Reason codes displayed | JSON calibrator + fallback | **Partially implemented** |
| Payee Mule | Account ingestion, profile & graph features | Implemented | Implemented (`mule-hybrid-v1`) | Accounts list endpoint missing (`GET /v1/accounts`) | Pseudonymous hashes / redaction | **Partially implemented** |
| Policy / SOP | RBI draft SOP YAML + Maker-Checker policy approval | Implemented | RiskFusion compatibility | Implemented (`/dashboard/admin/policies`) | SoD + audit hash chain | **Implemented** |
| Alerts | Alert generation, list, filter & detail | Detail route `/v1/alerts/{id}` missing | N/A | Scans first 200 items client-side | Tenant RLS / 404 isolation | **Partially implemented** |
| Cases | Complaint -> Case creation, triage & closure | Manual `POST /v1/cases` missing | N/A | Modal/form cannot create direct case | Maker-checker + audit log | **Partially implemented** |
| Evidence | Case evidence upload, SHA-256 & scan quarantine | Implemented (`/v1/cases/{id}/evidence`, `/v1/evidence/{id}/download`, `:scan-result`) | N/A | UI + `openapi.d.ts` missing | Magic-byte, size, quarantine enforcement | **Partially implemented** |
| Fund Tracing | Golden-hour bounded k-hop trace & escalation | List route `GET /v1/traces` missing | N/A | List view relies on case/manual ID | Max depth/nodes DoS guard | **Partially implemented** |
| Holds | Simulated hold propose & 2nd-user approve/reject | Implemented (`Simulated`) | N/A | Implemented (`/dashboard/holds`) | Self-approval SoD blocked (`409`/`403`) | **Simulated** |
| AI Investigator | Grounded EvidenceBundle + `EV:` draft verification | Bundle endpoint only | Implemented (`GroundedInvestigatorAgent`) | Synthesizes locally in JS | Prompt injection filter + read-only | **Partially implemented** |
| Consortium | Privacy-preserving salted indicators & rings | Implemented (`Simulated`) | Synthetic ScamWorld data | Implemented (`/dashboard/consortium`) | Salted HMAC + min cohort rules | **Simulated** |
| Reports | STR & NCRP `[DRAFT — NON-BINDING]` builder/list | List routes missing | N/A | Requires case navigation | Explicit non-binding marker | **Partially implemented** |
| Workers/Outbox | `FOR UPDATE SKIP LOCKED` queue, outbox relay, notices | Implemented (`Simulated` sink) | N/A | N/A | PII masked + `SandboxedEnvironment` | **Simulated** |
| Observability | Structlog JSON + PII redactor + `/metrics` + `/health/*` | Implemented (`/health/ready` uses `components`) | Drift reports | Health schema expects `checks` | Redactor strips tokens/PII | **Partially implemented** |
| Accessibility | WCAG 2.2 AA compliance across viewports | N/A | N/A | `NotificationBell` Axe serious failure | CSP headers + no inline XSS | **Partially implemented** |
