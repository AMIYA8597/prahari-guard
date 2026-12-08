# PRAHARI — Final System Architecture

**Last Updated**: 2026-12-05 (Milestone 1)

---

## 1. Architectural Style & Core Topology

PRAHARI is implemented as a **hexagonal modular monolith (`backend/`) paired with a Next.js 15 Backend-for-Frontend (`web/`) and an optional in-process AI/ML engine (`ai/`)**, backed by **Supabase PostgreSQL 16 (Row-Level Security)** and **Redis 7** (with Postgres/in-memory feature store fallbacks).

There are **no hidden microservices, no Kafka clusters, and no external core-banking connectors**. Every component visible in the repository runs directly in the API server, worker process, Next.js BFF server, PostgreSQL, or Redis.

---

## 2. Authoritative Diagram Index

| Diagram | File | Scope |
| --- | --- | --- |
| System Context | [system-context.mmd](docs/architecture/system-context.mmd) | Actors, synthetic switches, simulated output sinks |
| Container Architecture | [container-architecture.mmd](docs/architecture/container-architecture.mmd) | Browser SPA, Next.js BFF, FastAPI+Workers+AI, Postgres, Redis |
| Backend Component Graph | [backend-components.mmd](docs/architecture/backend-components.mmd) | Hexagonal dependency rule (`api -> application -> domain <- adapters`) |
| AI/ML & LangGraph Data Flow | [ai-ml-data-flow.mmd](docs/architecture/ai-ml-data-flow.mmd) | ScamWorld training -> ONNX + JSON calibration -> YAML fallback + `EV:` verifier |
| Security Trust Boundaries | [security-trust-boundaries.mmd](docs/architecture/security-trust-boundaries.mmd) | BFF cookie boundary -> JWT/HMAC/GCRA -> `tenant_tx` RLS -> AES-256-GCM & Quarantine |
| Deployment Architecture | [deployment-architecture.mmd](docs/architecture/deployment-architecture.mmd) | Local Docker Compose vs Render/Supabase/Upstash free-tier layout |

---

## 3. Subsystem Integration Contracts

### 3.1 Part 1 — Backend & Database (`backend/`, `supabase/`)
- **Hexagonal Layering**: Pure domain rules live in `backend/src/prahari/domain/` (enforced zero I/O, integer paise amounts, timezone-aware `Clock` injection). Infrastructure sits behind `ports/` Protocols in `adapters/`.
- **Database Integrity**: `supabase/migrations/` defines **49 tables** across **16 SQL migrations**, synchronized 1:1 with `adapters/db/tables.py`. Every tenant query executes inside `tenant_tx(tenant_id)` (`set_config('app.tenant_id', ..., true)`).
- **Audit & Outbox**: Payment decisions, holds, cases, policies, evidence files, and traces emit append-only `audit_log` + `*_events` rows + `outbox_events` inside the committing unit of work.

### 3.2 Part 2 — AI/ML & Fraud Intelligence (`ai/`)
- **Payer Scoring**: Uses `LocalPayerRiskProvider` (ONNX LightGBM + JSON isotonic/Platt calibrator + SHAP attribution) behind `Part1PayerModelAdapter`, falling back deterministically to `BaselinePayerModel` (YAML weights) on missing artifacts, timeouts, or schema violations.
- **Payee Mule & Graph**: Trained LightGBM/XGBoost/MLP/GraphSAGE/GAT pipelines documented in `ai/artifacts/manifests/` and `ai/artifacts/reports/full_evaluation_summary.json` on synthetic **ScamWorld** episodes.
- **Grounded Investigator**: Read-only LangGraph `GroundedInvestigatorAgent` takes an `EvidenceBundle` (`EV:` items), strips prompt-injection text, verifies every claim cites valid `EV:` IDs (fail-closed), and tags drafts `[DRAFT — NON-BINDING]` with `requires_human_review = True`.

### 3.3 Part 3 — Frontend & BFF (`web/`)
- **Single-Origin BFF**: Browser UI talks exclusively to `/api/auth/session` and `/api/proxy/[...path]`. Tokens stay in `httpOnly` `SameSite=Lax` cookies; JS code never accesses raw JWTs.
- **Role-Aware Console**: Dashboard, Alerts, Payments Simulator, Accounts, Cytoscape Graph Explorer, Cases & Evidence Quarantine, Fund Tracing, Maker-Checker Holds, Consortium Rings, Reports, Notifications, and Admin consoles.

### 3.4 Part 4 — Security & Privacy Controls
- **Authentication & Revocation**: JWKS/HS256 JWTs + `jti`/SHA-256 `TokenRevocationStore`, HMAC machine keys with nonce anti-replay, pre-auth + per-principal GCRA rate limits.
- **Data Protection**: AES-256-GCM field encryption (`core/crypto.py`), blind indexes, `structlog` PII redaction, cross-tenant `404`, and `case_evidence_files` SHA-256 + magic-byte + `QUARANTINED`/`CLEAN`/`INFECTED` state machine.
- **Safe ML Deserialization**: No `.pkl` execution in runtime inference paths; JSON calibrators + ONNX Runtime only.
