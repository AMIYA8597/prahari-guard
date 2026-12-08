# PRAHARI — Milestone 0 Repository & Integration Audit

**Audit Date**: 2026-12-05
**Repository**: `d:\work\prahari-Guard` (branch `phase/b13-delivery`, `HEAD` `8183045` + local Part 2/3/4 changes)
**Host Environment**: Windows 11, PowerShell 5.1, `uv 0.5.9`, Node `v24.18.0`, `npm 11.14.1`, `npx supabase 3.5.0`, Playwright `1.52.0`. `com.docker.service` is `Stopped` (requires admin elevation).

---

## 1. Subsystem Audit Summary

### 1.1 Part 1 — Backend & Database (`backend/`, `supabase/`)
- **Structure**: Hexagonal architecture (`domain/` -> `ports/` -> `application/` -> `adapters/` -> `api/` -> `workers/` -> `cli/`), FastAPI `create_app()`, SQLAlchemy 2.0 Core + `asyncpg`, `structlog` PII redaction, Prometheus `/metrics`.
- **Database Schema**: `supabase/migrations/` contains **16 SQL migrations** defining **49 tables** synchronized with `backend/src/prahari/adapters/db/tables.py`, using `tenant_tx` (`set_config('app.tenant_id', ..., true)`) + Postgres RLS + append-only triggers on `audit_log` and `*_events`.
- **OpenAPI Surface**: `uv run poe openapi` exports **81 paths**, **88 HTTP operations**, and **166 schemas** to `docs/openapi.json`.
- **Baseline Checks**:
  - `uv run poe check`: **PASSED** (213 files formatted, 0 lint errors, `mypy --strict` 141 files clean, **233 unit/property tests passed**, 28 deselected `[integration/redis/e2e/perf]`).
  - `uv run poe cov`: **PASSED** (`prahari.domain` **93.67%** >= 90%, overall >= 85%, 69 tests run).
  - `uv run poe sec`: **PASSED** (`bandit -r src -q` 0 issues; `pip-audit` clean).
  - `uv run poe test-e2e`: **PASSED** (3 scenarios passed).
  - `uv run poe perf`: **PASSED** (1 benchmark passed, `p95 < 30ms`).
  - `uv run poe test-int`: **NOT_RUN_ENV** (`DOCKER_OFFLINE` — 24 live Postgres/Redis integration tests collected).

### 1.2 Part 2 — AI/ML & Fraud Intelligence (`ai/`)
- **Structure**: ScamWorld synthetic generator, leakage guard, LightGBM/XGBoost/MLP/GraphSAGE/GAT trainers, ONNX exporter/loader (`ai/inference/{loader,provider}.py`), SHAP attribution, JSON Platt/isotonic calibrators, RiskFusion, and LangGraph `GroundedInvestigatorAgent` (`ai/investigator/graph.py`).
- **Artifacts**: `ai/artifacts/manifests/{payer-lgbm-v1,mule-hybrid-v1}.manifest.json` (`approval_state: "CALIBRATED"`), `ai/artifacts/reports/full_evaluation_summary.json`.
- **Baseline Checks**:
  - `uv run ruff check .`: **PASSED** (0 issues).
  - `uv run bandit -r . -x ./.venv,./tests -q`: **PASSED** (0 issues).
  - `uv run pytest`: **PASSED** (**39 passed**, including `tests/integration/test_e2e_workflows.py`).
- **Integration Findings**:
  - Backend `PaymentScoringService` (`backend/src/prahari/api/v1/deps_b6.py`) defaults exclusively to `BaselinePayerModel` (YAML heuristic) and does not load `Part1PayerModelAdapter` / `LocalPayerRiskProvider`.
  - Backend `investigator.py` serves evidence bundles only; `GroundedInvestigatorAgent` has no backend HTTP generation route.
  - `ai/inference/loader.py` resolves absolute Windows manifest paths (`D:\work\prahari-Guard\...`) without `AI_ROOT` fallback.
  - `full_evaluation_summary.json` still mentions `.pkl` calibrator filename on line 198 although Part 4 migrated calibrators to `.json`.

### 1.3 Part 3 — Frontend & Analyst Experience (`web/`)
- **Structure**: Next.js 15 App Router, BFF cookie routes (`/api/auth/session`, `/api/proxy/[...path]`), middleware session gating, TanStack Query, Cytoscape graph workspace, Recharts charts, RBAC-gated admin views.
- **Baseline Checks**:
  - `npm run check`: **PASSED** (`tsc --noEmit` 0 errors, `eslint --max-warnings=0` 0 warnings, `vitest run` **24 tests across 5 files passed**).
  - `.next` production build exists.
  - `npm run test:e2e` (Playwright): **FAILED (3 passed, 2 failed)**:
    1. Test 4 (`Journey F`) fails at `/signin` (`"Token has been revoked"`) because `web/e2e/support/run_e2e_backend.py` returns static pre-minted JWTs without `jti` across tests after Test 3 signs out `analyst_prba`.
    2. Test 5 fails Axe WCAG serious violation (`label-content-name-mismatch` in `NotificationBell.tsx` unread counter `<span>`), plus potential `secure: isProd` cookie issue on plain `http://localhost:3010`.
- **Contract & UX Findings**:
  - `web/src/types/api/openapi.d.ts` was not regenerated after Part 4 added evidence upload/download/scan and token-revocation endpoints.
  - `docs/UI_IMPLEMENTATION_STATUS.md` & `docs/FRONTEND_API_MAPPING.md` record missing Part 1 endpoints (`GET /v1/alerts/{id}`, `POST /v1/cases`, `GET /v1/traces`, `GET /v1/investigator/cases/{id}/drafts`, `GET /v1/reports/{str,ncrp}`, `GET /v1/accounts`, `GET /v1/dashboard/summary`, `GET /v1/me/tenants`, `GET /v1/admin/tenants`).
  - Part 4 case evidence endpoints (`POST/GET /v1/cases/{id}/evidence`, `GET /v1/evidence/{id}/download`, `POST /v1/admin/evidence/{id}:scan-result`) are not surfaced in `web/` case UI.

### 1.4 Part 4 — Security & Privacy Hardening (`SECURITY.md`, `backend/tests/security/`)
- **Implemented Controls**: Token revocation store + logout/admin session revoke, AES-256-GCM PII encryption + blind indexing, evidence attachment SHA-256 + magic-byte validation + quarantine state machine (`20261205120000`, `130000`), JSON-only calibrators, GCRA pre-auth/per-principal rate limits, prompt-injection sanitizer + `EV:` validator, BFF `httpOnly` cookie session, and `test_pentest_scenarios.py`.
- **Open Items Recorded**: Upstream npm advisories in `web` major deps, live DB RLS validation pending Docker Desktop start.

---

## 2. Milestone 0 Gate Determination

- **Scope Freeze**: Documented (`PRODUCT_SCOPE.md`, `SYSTEM_CAPABILITIES.md`, `SYSTEM_LIMITATIONS.md`, `INTEGRATION_DECISIONS.md`).
- **Audit Gate**: **COMPLETE — Proceed to Milestone 1 (Architecture) and Milestones 2–7 (Code Reconciliation)** with no source edits performed during Milestone 0.
