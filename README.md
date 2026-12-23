# PRAHARI — AI-Enabled Payment Trust & Fraud Investigation Platform

[![CI](https://github.com/AMIYA8597/prahari-Guard/actions/workflows/ci.yml/badge.svg)](https://github.com/AMIYA8597/prahari-Guard/actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/license-TBD-lightgrey.svg)](#license)

**PRAHARI** is an end-to-end, synthetic fintech research platform for detecting authorised-push-payment (APP) scams, identifying downstream mule accounts, tracing scam proceeds across fictional banks, and supporting evidence-grounded investigation workflows.

It combines a **FastAPI backend**, a **PostgreSQL/Supabase multi-tenant data layer**, an **Next.js operations console**, a **Postgres/Redis worker pipeline**, and an **AI/ML workspace** for payer risk, mule risk, graph intelligence, RAG, explainability, and grounded investigation drafts.

> PRAHARI is a portfolio and research implementation using synthetic identities and fictional banks. It is not a live payment system and does not submit real STR/NCRP reports or issue real debit holds.

---

## Why this project matters

Most fraud demonstrations stop at a model or dashboard. PRAHARI connects the complete operating flow:

```text
Payment attempt
  -> tenant authentication and policy enforcement
  -> payer, payee, feature-store, consortium and mule-risk inputs
  -> versioned policy evaluation
  -> idempotent decision persistence
  -> transactional outbox and worker jobs
  -> alert, case, hold, trace, notice or investigation output
  -> human review and append-only audit trail
```

The project is designed around the failure boundaries that matter in a regulated financial system:

- Money is represented as integer paise.
- Datetime operations are timezone-aware and support IST business rules.
- Tenant-scoped reads and writes are designed around PostgreSQL Row-Level Security.
- State changes are mirrored through append-only events and audit records.
- Side effects are queued through a transactional outbox.
- AI-generated text is evidence-grounded, non-binding, and reviewable by a human.
- Live banking, FIU, NPCI, core-banking, and real-scam integrations are explicitly outside the implemented scope.

---

## Key capabilities

### UI & operations console

- Next.js 16 dashboard for payments, accounts, alerts, cases, holds, traces, consortium networks, reports, models, and administration
- React 19, TypeScript, TanStack Query, Zod, Tailwind, Recharts, Cytoscape, and Radix UI
- Role-aware navigation and permission-gated actions
- Supabase authentication support and a server-side API proxy/BFF
- Evidence upload and review workflows
- Evidence-reference and claim-to-citation presentation
- Human approval and rejection dialogs for AI drafts
- Responsive Playwright journeys and accessibility-oriented checks

### Backend platform

- FastAPI application factory with structured middleware and RFC 9457 error responses
- Async SQLAlchemy Core and asyncpg for PostgreSQL access
- Supabase Auth JWKS/HS256 verification and HMAC-authenticated machine API access
- Tenant and role/permission enforcement with separation-of-duty checks
- Integer-paise payment and hold calculations
- Versioned YAML policy DSL and model configuration
- Payer baseline scoring and optional ONNX payer-model integration
- Idempotent payment decisions and conflict-safe replay handling
- Redis, PostgreSQL, resilient, and in-memory feature-store implementations
- Transactional outbox with `FOR UPDATE SKIP LOCKED` job claiming
- Deadline sweepers for payments and SOP holds
- Golden-hour fund tracing, consortium indicators, and bounded graph traversal
- Synthetic STR/NCRP-style report builders
- Hash-chained audit verification
- Evidence MIME validation, malware scanning, quarantine, and approved-download controls

### AI / machine learning

- Synthetic ScamWorld ecosystem and label simulation
- Payer-risk feature engineering and calibrated LightGBM modelling
- Mule-risk tabular features and hybrid graph/tabular modelling
- GraphSAGE/GAT model experiments and network embeddings
- ONNX export and file-backed model registry workflows
- SHAP and graph/mule explanation utilities
- Data drift, prediction, calibration, and concept-drift monitoring
- RAG ingestion, hybrid retrieval, reranking, and citation evaluation
- LangGraph-based investigator workflow with scoped read-only tools
- Evidence-ID, policy-citation, amount, and banned-overclaim validation
- English, Hindi, and Bengali draft output support
- Deterministic fallback so drafting can continue when an external LLM is unavailable

### Security & trust controls

- PostgreSQL tenant isolation and `FORCE ROW LEVEL SECURITY`
- Append-only tables with database mutation guards
- AES-256-GCM PII encryption and HMAC-SHA256 blind indexes
- Key-provider abstractions for environment, Vault, and KMS-backed operations
- JWT revocation, replay-protected request signing, nonce checks, and GCRA rate limiting
- PII-redacting structured JSON logging
- SSRF and private-network protections for webhook delivery
- Evidence quarantine, magic-byte validation, ClamAV integration, and failed-scan fail-close behaviour
- Security headers, body limits, trusted-proxy handling, and permission checks
- Secret scanning, Gitleaks, Bandit, dependency auditing, and DAST-style CI coverage

---

## End-to-end platform flow

```mermaid
flowchart LR
    UI[Next.js Operations Console] --> BFF[Next.js API Proxy / Auth Session]
    BFF --> API[FastAPI Backend]

    API --> AUTH[JWT / Machine Auth / RBAC]
    API --> TXN[Payment & Payer Scoring]
    API --> FEATURES[Redis / PostgreSQL Features]
    API --> POLICY[Versioned Policy Engine]
    API --> DB[(Supabase PostgreSQL)]

    TXN --> ML[Baseline or ONNX Payer Model]
    ML --> POLICY

    POLICY --> DECISION[Idempotent Payment Decision]
    DECISION --> OUTBOX[Transactional Outbox]
    OUTBOX --> WORKER[Postgres Job Worker]

    WORKER --> ALERT[Alerts / Cases]
    WORKER --> HOLD[SOP Hold Workflows]
    WORKER --> TRACE[Fund Tracing]
    WORKER --> NOTICE[Notices / Webhooks]
    WORKER --> CONSORTIUM[Consortium Intelligence]

    ALERT --> INVESTIGATOR[Evidence Bundle / AI Investigator]
    HOLD --> INVESTIGATOR
    TRACE --> INVESTIGATOR
    INVESTIGATOR --> REVIEW[Human Approval]
    REVIEW --> AUDIT[Append-only Audit / Draft Report]
```

---

## Architecture

PRAHARI uses a modular-monolith structure with hexagonal boundaries:

```text
web/
  Next.js UI -> session/auth BFF -> backend API

backend/src/prahari/
  api/           HTTP schemas, routers, security, middleware
  application/   orchestrates use cases through ports
  domain/        pure Python rules and state machines
  ports/         repository, clock, model, feature and service contracts
  adapters/      PostgreSQL, Redis, models, notifications, evidence storage
  workers/       queue polling, outbox relay and scheduled sweepers
  core/          IDs, money, crypto, logging, errors and pagination

ai/
  simulation     synthetic fraud data and graph generators
  features       payer, mule and graph feature builders
  models         payer, mule, GraphSAGE, GAT and hybrid models
  evaluation     calibration, metrics, ablation and subgroup checks
  inference      loader, registry, provider and fallback
  rag            policy ingestion and evidence retrieval
  investigator   grounded LangGraph investigation workflow

supabase/
  migrations/    source-of-truth database schema
  seed.sql       synthetic identities and tenants
```

Core architecture documentation:

- [System Design](docs/system-design.md)
- [Architecture Notes](docs/FRONTEND_ARCHITECTURE.md)
- [Data Model and RLS](docs/data-model.md)
- [AI/ML Architecture](docs/AI_ML_ARCHITECTURE.md)
- [Domain Rules](docs/domain-rules.md)
- [API Documentation](API_DOCUMENTATION.md)
- [OpenAPI JSON](docs/openapi.json)
- [Architecture Decision Records](docs/adr/)
- [Codebase Map](docs/CODEBASE_MAP.md)

---

## Security and data model

### Tenant isolation

Every tenant-scoped database operation is intended to run through a tenant transaction that sets the PostgreSQL session context. RLS policies provide defence in depth for API and worker roles.

The repository includes:

- Tenant-scoped memberships and roles
- Platform, consortium, network, and tenant scopes
- `FORCE ROW LEVEL SECURITY`
- Separate API, worker, and read-only PostgreSQL roles
- Append-only mutation guards
- Composite-key and partition hardening migrations
- Security-definer tenant lookup functions

### PII and secrets

- AES-256-GCM for protected PII fields
- HMAC-SHA256 blind indexes for deterministic lookup
- Key-ID-prefixed ciphertext
- Synthetic-only seed data
- Structlog PII-redaction processor
- Secret and environment configuration outside source control

### Auditability

The audit implementation uses a tenant-linked hash chain:

```text
entry hash = SHA-256(previous hash || canonical JSON(entry body))
```

Payment decisions, events, holds, cases, and human actions are represented through event and audit structures where implemented. Audit verification is available through the backend and CLI.

---

## AI investigator

The investigator is intentionally designed as a **read-only drafting assistant**, not an autonomous fraud decision engine.

It:

1. Retrieves a case evidence bundle.
2. Grounds claims against `EV:<KIND>:<id>` evidence references.
3. Optionally searches the policy RAG corpus.
4. Produces an English, Hindi, or Bengali draft.
5. Validates claims, citations, policy references, and amount consistency.
6. Requires human approval or rejection.
7. Separates analyst-composed drafts from model-generated drafts.

The UI is implemented in [InvestigatorPanel.tsx](web/src/components/ai/InvestigatorPanel.tsx).

Generated drafts cannot approve themselves, issue holds, submit regulatory reports, or alter payment decisions.

---

## Repository layout

```text
.
├── ai/                 Synthetic data, ML, graph, RAG and investigator code
├── backend/            FastAPI backend, domain, ports, adapters and workers
├── web/                Next.js 16 operations console
├── supabase/           PostgreSQL migrations and synthetic seed data
├── docker/             Backend-AI and container build definitions
├── docs/               Architecture, security, ML, API and runbook documentation
├── scripts/            SBOM and load-test utilities
├── evidence/           Verification evidence produced by prior runs
└── docker-compose.yml  Local Redis, app, worker and web services
```

---

## Technology stack

| Area | Technologies |
|---|---|
| Backend | Python 3.12, FastAPI, Uvicorn, Pydantic v2 |
| Database | Supabase/PostgreSQL, SQLAlchemy 2 Core, asyncpg |
| Cache / queue | Redis 7, PostgreSQL job table, transactional outbox |
| Auth | Supabase Auth, JWKS, HS256 compatibility, HMAC machine authentication |
| Crypto | AES-256-GCM, HMAC-SHA256, cryptography, SecretStr |
| ML | LightGBM, XGBoost, PyTorch Geometric, ONNX, SHAP, Evidently |
| Agent/RAG | LangGraph, scoped tooling, hybrid retrieval |
| Frontend | Next.js 16, React 19, TypeScript, Tailwind, TanStack Query |
| UI components | Radix UI, Recharts, Cytoscape |
| Testing | pytest, Hypothesis, Vitest, Playwright, Schemathesis, Locust |
| Quality | Ruff, mypy, Bandit, pip-audit, npm audit, Gitleaks, detect-secrets |
| Delivery | Docker, Docker Compose, GitHub Actions |
| Package managers | uv, npm |

---

## Local setup

### Prerequisites

- Windows 11 / PowerShell
- Python 3.12
- Node.js and npm
- uv
- Docker Desktop
- Supabase CLI
- Git

### Backend and database

```powershell
Set-Location backend
uv sync --all-extras
Copy-Item .env.example .env
uv run python scripts\gen_keys.py
```

Start Redis and the local Supabase stack:

```powershell
Set-Location ..
docker compose up -d redis
uv --directory backend run poe db-start
uv --directory backend run poe db-reset
```

Start the API:

```powershell
uv --directory backend run poe dev
```

The API is available at `http://127.0.0.1:8000` by default.

### Frontend

```powershell
Set-Location web
npm ci
Copy-Item .env.example .env.local
npm run dev
```

The dashboard is available at `http://127.0.0.1:3000`.

### Fast end-to-end UI harness

The Playwright harness can start the Next.js app and an in-memory FastAPI backend for a local end-to-end demonstration:

```powershell
Set-Location web
npm run test:e2e
```

This harness validates UI and HTTP integration against in-memory repositories. It is not a substitute for live PostgreSQL, Redis, RLS, worker, or real-banking verification.

---

## Verification commands

Run backend checks from `backend/`:

```powershell
uv run poe fmt-check
uv run poe lint
uv run poe type
uv run poe test
uv run poe cov
uv run poe sec
uv run poe test-int
uv run poe test-e2e
uv run poe perf
```

Run the combined backend quality task:

```powershell
uv run poe check
```

Run AI workspace checks from `ai/`:

```powershell
uv sync --all-extras
uv run ruff check .
uv run mypy .
uv run pytest
```

Run frontend checks from `web/`:

```powershell
npm run check
npm run build
npm run test:e2e
```

Run repository secret scanning from the repository root:

```powershell
uv --directory backend run pre-commit run --all-files
```

Do not use live database reset or destructive commands against a remote Supabase project.

---

## Current implementation status

PRAHARI contains implemented research and prototype layers across:

- Backend APIs and domain state machines
- PostgreSQL migrations and RLS
- Redis/Postgres/in-memory feature stores
- Worker queue and transactional outbox
- Payment policy and hold workflows
- Fund tracing and consortium intelligence
- Evidence bundles and human-review drafts
- AI/ML training, evaluation, and inference experiments
- Next.js operations console
- Docker and CI automation

Some boundaries remain simulated or prototype-grade:

- There are no live UPI, CBS, NPCI, LEA, FIU, NCRP, or core-banking integrations.
- Holds, notices, consortium signals, STR/NCRP exports, and webhook delivery are simulated or require real authorized integrations.
- Payer and mule artifacts are trained or evaluated on synthetic/dataset-specific data.
- Tracked model manifests may point to artifacts that must be mounted or generated locally.
- Fast end-to-end browser tests use in-memory repositories rather than the full live data stack.
- Coverage and verification status should be taken from the commands and reports in the repository, not assumed.

Read the authoritative status documents before deployment or interview demonstrations:

- [Project Status](PROJECT_STATUS.md)
- [System Capabilities](SYSTEM_CAPABILITIES.md)
- [Known Limitations](KNOWN_LIMITATIONS.md)
- [Progress Log](docs/progress.md)
- [System Limitations](SYSTEM_LIMITATIONS.md)
- [Testing Guide](TESTING_GUIDE.md)

---

## API overview

The backend exposes route groups for:

- Authentication and memberships
- Payments and trusted-confirmation workflows
- Customer controls
- Alerts and cases
- Temporary debit holds
- Evidence upload and review
- Complaints and fund tracing
- Consortium indicators and clusters
- AI draft generation and human review
- STR/NCRP-style reporting
- Policy and model administration
- Worker ticks, health, metrics, and version information

See [API_DOCUMENTATION.md](API_DOCUMENTATION.md), [docs/api.md](docs/api.md), and [docs/openapi.json](docs/openapi.json).

---

## Testing strategy

The repository uses multiple test layers:

| Layer | Purpose |
|---|---|
| Unit/property | Pure domain rules, state machines, policy, crypto, cursor and trace invariants |
| API | FastAPI routing, authorization, schemas, idempotency and error responses |
| Integration | PostgreSQL/RLS, Redis, worker and repository behavior |
| Security | Prompt injection, identity, evidence, SSRF, tenancy and penetration scenarios |
| AI/ML | Leakage, parity, portability, calibration, RAG, investigator grounding and registry gates |
| E2E | Multi-bank flows and browser journeys |
| Performance | Scoring latency and load-test behavior |

Test and benchmark evidence is documented in [docs/testing.md](docs/testing.md), [E2E_TEST_REPORT.md](E2E_TEST_REPORT.md), [LOAD_TEST_REPORT.md](LOAD_TEST_REPORT.md), and [PERFORMANCE_BASELINE.md](PERFORMANCE_BASELINE.md).

---

## Deployment and operations

The repository includes:

- Multi-stage backend Dockerfile
- Optional backend-AI container build
- Docker Compose definitions
- GitHub Actions quality, integration, Docker, DAST, and secret workflows
- GitHub ticker and keepalive workflows
- Health, readiness, metrics, and version endpoints
- Deployment, key-rotation, recovery, incident-response, and retention documentation

Useful operations documents:

- [Deployment Guide](DEPLOYMENT_GUIDE.md)
- [Docker Verification](DOCKER_VERIFICATION_REPORT.md)
- [Recovery Procedures](RECOVERY_PROCEDURES.md)
- [Runbooks](docs/runbooks/)
- [Incident Response](docs/INCIDENT_RESPONSE.md)
- [Logging Policy](LOGGING_POLICY.md)
- [Metrics Catalog](METRICS_CATALOG.md)

---

## Project standards

Engineering decisions and repository rules include:

- Python 3.12
- Windows-native PowerShell workflows
- Python packaging and tasks through uv and poethepoet
- Pydantic v2 request validation
- SQLAlchemy Core for database access
- Async I/O for application operations
- Integer paise for money
- `UUIDv7` primary keys
- UTC storage and IST business-rule application
- RLS and tenant transaction context
- Conventional commits
- Synthetic-only data
- Security-first, audit-oriented implementation

The repository engineering rules are maintained in [AGENTS.md](AGENTS.md).

---

## Author

**Amiya Chowdhury**

- M.Tech in Computer Science & Engineering, NIT Rourkela
- Backend, fintech, security, AI/ML systems, and full-stack engineering
- GitHub: [AMIYA8597](https://github.com/AMIYA8597)

---

## Contributing

Contributions should preserve the project's security and auditability boundaries:

1. Never introduce real PII or real bank identifiers.
2. Keep money as integer paise.
3. Keep SQL parameterized and tenant-scoped.
4. Keep domain code independent of FastAPI and SQLAlchemy.
5. Use migrations for database schema changes.
6. Preserve append-only audit/event semantics.
7. Add tests for every behavior change.
8. Update relevant architecture or operational documentation.

---

## License

A license has not yet been finalized. The repository should not be considered open-source until a license file is added.
#   p r a h a r i - g u a r d 
 
 
