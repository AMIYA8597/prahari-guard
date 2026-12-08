# PRAHARI — System Capabilities Inventory

**Audit Baseline Date**: 2026-12-05 (Milestone 0 — pre-Part 5 code edits)
**Rule**: Every capability status below reflects direct code inspection and baseline test runs; simulated external boundaries are explicitly labeled.

| Domain | Capability | Classification | Evidence / Source |
| --- | --- | --- | --- |
| **Backend Core** | FastAPI app factory, CORS, request ID, body limit, security headers, GCRA rate limiting | **Implemented** | `backend/src/prahari/main.py`, `api/security.py`, `api/middleware/` |
| **Backend Core** | Integer paise currency arithmetic (`int` / Postgres `bigint`) & IST (`Asia/Kolkata`) clock injection | **Implemented** | `backend/src/prahari/core/{money,clock,timeutil}.py`, ruff `banned-api` |
| **Backend Core** | UUIDv7 ID generation & PII AES-256-GCM encryption + HMAC-SHA256 blind indexing | **Implemented** | `backend/src/prahari/core/{ids,crypto}.py` |
| **Auth & RBAC** | Supabase JWKS / HS256 JWT validation + `memberships` RBAC/ABAC/SoD (38 permissions) | **Implemented** | `backend/src/prahari/domain/authz.py`, `api/security.py` |
| **Auth & RBAC** | HMAC-SHA256 machine auth with timestamp window & nonce replay guard | **Implemented** | `backend/src/prahari/api/security.py` |
| **Auth & RBAC** | Token revocation (`POST /v1/auth/logout`, admin revoke-sessions) + Redis/Postgres/memory stores | **Implemented** | `adapters/auth/token_revocation.py`, `api/v1/admin_auth.py` |
| **Scoring & Policy** | Payer-side APP scam feature assembly & YAML baseline logistic scorer (`p95 < 30ms`) | **Implemented** | `application/payments/scoring_service.py`, `tests/perf/test_scoring_perf.py` |
| **Scoring & Policy** | Payee-side mule risk & graph features (baseline YAML + `ai/` hybrid GNN/tabular artifacts) | **Partially implemented** | `ai/inference/`, `backend/src/prahari/api/v1/deps_b6.py` (ONNX bridge pending Milestone 4) |
| **Scoring & Policy** | Versioned YAML SOP (`rbi_draft_2026_09_11.yaml`) & Policy evaluation engine + draft/approve workflow | **Implemented** | `backend/config/policy/`, `api/v1/admin_policies.py` |
| **Alerts & Cases** | Fraud alert generation, list/filter/triage, and complaint-to-case workflow | **Partially implemented** | `api/v1/cases.py` (`GET /v1/alerts/{id}` & `POST /v1/cases` missing at baseline) |
| **Evidence Management** | Case attachment upload, magic-byte/MIME validation, SHA-256 hash, scan/quarantine verdict (`supabase/migrations/20261205120000`) | **Partially implemented** | Backend `api/v1/evidence.py` implemented; frontend UI + `openapi.d.ts` missing at baseline |
| **Holds & Funds** | Simulated hold proposal, maker-checker 2-person approval (`HOLD_APPROVE`), cap enforcement | **Simulated** | `api/v1/holds.py`, `domain/authz.py` (no real core-banking hold API) |
| **Fund Tracing** | Golden-hour bounded k-hop downstream fund trace & bank/NPCI escalation tracking | **Partially implemented** | `api/v1/trace.py` (`GET /v1/traces` list route missing at baseline) |
| **AI Investigator** | Read-only LangGraph `GroundedInvestigatorAgent` with `EV:` citation verifier & prompt-injection guard | **Partially implemented** | `ai/investigator/graph.py` tested standalone; frontend synthesizes locally (`InvestigatorPanel.tsx`) |
| **Notifications & Webhooks** | Transactional outbox + Jinja2 `SandboxedEnvironment` SMS/email/in-app dispatch + webhook delivery | **Simulated** | `adapters/notify/`, `workers/`, notices sent to simulated sink |
| **Consortium Intelligence** | Cross-bank salted HMAC-SHA256 indicator sharing, ring/network summaries (`PRBA`/`PRBB`/`PRBC`) | **Simulated** | `api/v1/consortium.py` (synthetic bank participants only) |
| **Regulatory Exports** | STR & NCRP dossier JSON builders marked `[DRAFT — NON-BINDING]` | **Simulated / Partially implemented** | `api/v1/cases.py` build/submit exists; list routes `/v1/reports/{str,ncrp}` missing |
| **ML Pipeline (`ai/`)** | ScamWorld synthetic generator, leakage guard, LightGBM/XGBoost/MLP/GraphSAGE/GAT training, ONNX, SHAP, RiskFusion | **Implemented (on synthetic data)** | `ai/`, `ai/artifacts/reports/full_evaluation_summary.json` (39 pytest passed) |
| **Frontend (`web/`)** | Next.js 15 console, BFF cookie proxy (`httpOnly`), Cytoscape graph, Recharts, Simulator, Admin console | **Partially implemented** | `web/` (5 E2E journeys exist; 2 failed at baseline due to E2E token reuse & `NotificationBell` Axe violation) |
| **Multi-tenancy & RLS** | Supabase Postgres RLS `tenant_tx`, trigger-protected append-only audit/events, 49 tables across 16 SQL migrations | **Implemented (DB offline at baseline)** | `supabase/migrations/`, `adapters/db/tenant_tx.py` (Docker offline blocks live execution) |
| **Security & Observability** | Structlog PII redaction, Prometheus `/metrics`, bandit/pip-audit/pentest suite | **Implemented** | `core/{logging,metrics}.py`, `tests/security/test_pentest_scenarios.py` |
| **Real Payment / Bank APIs** | Live UPI switches, CBS account freezing, live NCRP/FIU submission | **Out of scope** | Prohibited without authorized production integration |
