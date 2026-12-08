# PRAHARI — Product Scope

**Version**: Part 5 Scope Freeze (2026-12-05)
**Branch**: `phase/b13-delivery` (`HEAD` `8183045` + local Part 2/3/4 working tree)
**Domain Classification**: Research and simulation platform for AI-assisted Authorized Push Payment (APP) scam prevention, mule account risk intelligence, and golden-hour cyber-fraud workflow simulation.

---

## 1. Product Purpose

PRAHARI integrates four layers into a unified research and demonstration platform:

1. **Part 1 — Backend & Database (`backend/`, `supabase/`)**: FastAPI + SQLAlchemy 2.0 Core + Supabase Postgres (RLS) modular monolith providing deterministic payment risk scoring, SOP/policy evaluation, alert and case workflows, maker-checker simulated holds, BFS/k-hop fund tracing, privacy-preserving consortium simulation, PII field encryption, transactional outbox, and tamper-evident hash-chained audit logs.
2. **Part 2 — AI/ML & Fraud Intelligence (`ai/`)**: Synthetic ScamWorld dataset generator, leakage-checked feature pipelines, LightGBM/XGBoost/MLP/GraphSAGE/GAT models, ONNX inference engine, SHAP attribution, Platt/isotonic calibration (`*.json`), RiskFusion engine, and read-only LangGraph `GroundedInvestigatorAgent`.
3. **Part 3 — Frontend & Analyst Experience (`web/`)**: Next.js 15 App Router console with HttpOnly cookie BFF proxy (`/api/proxy/[...path]` + `/api/auth/session`), Cytoscape graph explorer, Recharts analytics, interactive AI Investigator panel, simulator tools, and RBAC-gated admin views.
4. **Part 4 — Security & Privacy Hardening**: Token revocation (`POST /v1/auth/logout`, `POST /v1/admin/users/{user_id}:revoke-sessions`), evidence attachment upload + SHA-256 verification + quarantine/scan workflow (`supabase/migrations/20261205120000`, `130000`), JSON calibrator migration, pre-auth + per-principal GCRA rate limiting, and adversarial security regression tests (`backend/tests/security/`, `web/tests/security.test.ts`).

---

## 2. Explicit Scope Boundaries

### 2.1 In Scope (Research & Simulation Platform)
- **Payer-side APP scam risk assessment**: Deterministic YAML baseline scoring + optional ONNX LightGBM scoring and explainable reason codes (`Implemented` / `Partially implemented` at Part 1↔Part 2 HTTP bridge prior to Milestone 4).
- **Payee-side mule account risk assessment**: Graph-aware and hybrid scoring pipelines (`ai/`) plus backend account risk profiles (`Simulated` / `Implemented`).
- **Transaction and account graph intelligence**: Multi-hop account/edge ingestion, community clustering, Cytoscape graph exploration (`Implemented` on synthetic data).
- **Fraud alert generation**: Policy rule evaluation + score thresholding + alert triage (`Implemented`, minus missing `GET /v1/alerts/{alert_id}` detail route prior to Milestone 2).
- **Complaint-to-investigation case management**: NCRP/branch complaint ingestion, automated/manual case creation, SOP SLA tracking (`Asia/Kolkata`), maker-checker assignments, evidence attachment & quarantine (`Implemented`, minus `POST /v1/cases` manual creation route prior to Milestone 2).
- **Golden-hour downstream fund tracing**: Bounded k-hop BFS/path tracing with branch/NPCI reporting cutoffs (`Implemented`).
- **Simulated hold request and approval workflows**: Two-person maker-checker state transitions, amount caps, and simulated outbox webhooks (`Simulated` / `Implemented` internal workflow, **never freezes real accounts**).
- **Evidence-grounded AI investigation assistance**: LangGraph `GroundedInvestigatorAgent` validating `EV:` citations against read-only bundles and prompting human confirmation (`Implemented` in `ai/`, `Partially implemented` across backend↔frontend prior to Milestone 4/5).
- **Privacy-preserving consortium intelligence simulation**: HMAC-SHA256 salted account/device hashes, k-anonymity/band threshold reporting across fictional `PRBA`/`PRBB`/`PRBC` banks (`Simulated`).
- **Model monitoring & risk analytics**: PSI/KS drift checks, shadow comparison (`ai/` + backend monitoring routes), synthetic scenario execution (`Implemented` / `Simulated`).

### 2.2 Strictly Out of Scope (Non-Negotiable Simulation Guardrails)
PRAHARI **does NOT** and **MUST NOT claim to**:
- Execute, route, settle, or intercept actual UPI, IMPS, NEFT, or RTGS payments (`Out of scope`).
- Connect to live bank core banking systems (CBS), customer PII databases, or KYC registries (`Out of scope`).
- Place legal freezes, liens, or debits on real customer bank accounts (`Out of scope`).
- Reverse or recover real funds (`Out of scope`).
- Connect to live NPCI/RBI/I4C/NCRP/FIU-IND APIs or interbank fraud networks (`Out of scope`).
- Render legally binding fraud determinations, regulatory filings, or automated punitive actions without human analyst sign-off (`Out of scope`).

---

## 3. Feature Classification Legend

| Status | Meaning |
| --- | --- |
| **Implemented** | Complete working implementation backed by persistence/logic and passing automated verification. |
| **Partially implemented** | Working core exists in one or more layers, but end-to-end wiring or edge routes are incomplete (target of Part 5 milestones). |
| **Mocked** | Uses deterministic in-memory test doubles or stub adapters in place of external infrastructure. |
| **Simulated** | Intentionally operates on synthetic banks (`PRBA`, `PRBB`, `PRBC`), synthetic notifications/webhooks, or synthetic regulatory exports (`[DRAFT — NON-BINDING]`). |
| **Planned** | Specified in multi-layer roadmap documents but intentionally deferred. |
| **Not implemented** | No code exists in the repository. |
| **Out of scope** | Excluded from PRAHARI by regulatory, ethical, or simulation-boundary policy. |
