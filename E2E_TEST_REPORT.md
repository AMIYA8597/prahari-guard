# PRAHARI End-to-End Test Report

- **Date**: 2026-12-05
- **Verification Environment**: Windows 11 + PowerShell 5.1, FastAPI/Uvicorn (`127.0.0.1:8010`), Next.js 15.5.29 (`127.0.0.1:3010`), Python 3.12 (`uv`), Chromium (Playwright)

---

## 1. Automated Suite Execution Summary (Post-Final-Edit Run)

| Suite | Command | Passed | Failed | Skipped / Not Run | Notes |
| --- | --- | ---: | ---: | ---: | --- |
| **Backend Default Suite (`poe check`)** | `Set-Location backend; uv run poe check` | **254** | **0** | 28 deselected | Covers unit, property, API, Schemathesis fuzz, and security tests; ruff + mypy `--strict` (`143` files) clean. |
| **Backend Coverage (`poe cov`)** | `Set-Location backend; uv run poe cov` | **254** | **0** | 28 deselected | Overall **85.87%** (`>= 85%`); `prahari.domain` **93.39%** (`>= 90%`, `77 passed`). |
| **Backend 3-Bank Scenarios (`poe test-e2e`)** | `Set-Location backend; uv run poe test-e2e` | **3** | **0** | — | `digital_arrest`, `mule_ring`, `kirana_fp_guard`. |
| **Backend Scoring SLA (`poe perf`)** | `Set-Location backend; uv run poe perf` | **1** | **0** | — | `test_scoring_p95_under_30ms_t_pay_13`. |
| **Backend Live Postgres & Redis (`poe test-int`)** | `Set-Location backend; uv run poe test-int` | 0 | 0 | **24 `NOT_RUN_ENV`** | Blocked by stopped local Docker Desktop service (`com.docker.service`). |
| **AI/ML Full Suite** | `Set-Location ai; uv run pytest` | **41** | **0** | 0 | Includes calibration, hetero GNN, fusion, ONNX bridge (`test_backend_bridge.py`), RAG, and security. |
| **Frontend Static & Vitest (`npm run check`)** | `Set-Location web; npm run check` | **28** (`6` files) | **0** | 0 | `tsc --noEmit` + `eslint --max-warnings=0` clean. |
| **Frontend Playwright Browser E2E** | `Set-Location web; npm run test:e2e` | **6** | **0** | 0 | Full Chromium UI + BFF + FastAPI execution (`26.5 s`). |

---

## 2. Verified Playwright Browser User Journeys (`web/e2e/journeys.spec.ts`)

1. **Journey A & B (`Analyst reviews alert, account mule profile, Cytoscape graph, and linked case`)** — `PASS (3.8s)`: Logs in via BFF `/api/auth/session` `httpOnly` cookie, inspects alert detail (`GET /v1/alerts/{id}`), reviews Cytoscape + accessible node/edge table, promotes/opens investigation case, and uploads case evidence.
2. **Journey G (`Evidence Quarantine Scan Approval, Traces & Accounts Directory`)** — `PASS (1.4s)`: Verifies `PRBA` pseudonymous Account Directory (`GET /v1/accounts`), Golden-Hour Trace list (`GET /v1/traces`), evidence malware-scan approval (`POST /v1/admin/evidence/{id}:scan-result`), approved download (`GET /v1/evidence/{id}/download`), and admin user tenant-filtered roles + session revocation modal (`POST /v1/admin/users/{id}:revoke-sessions`).
3. **Journey C (`Fund Tracing review and recommendation acceptance`)** — `PASS (1.1s)`: Reviews multi-hop trace allocation and records recommendation disposition.
4. **Journey D & E (`Restricted Analyst vs Nodal Officer Hold Approval & AI Draft Review`)** — `PASS (2.4s)`: Confirms regular Analyst sees hold approval restriction (`403` blocked), Nodal Officer approves hold, and Analyst triggers `POST /v1/investigator/cases/{id}/drafts:generate` + reviews AI grounded draft.
5. **Journey F (`Cross-institution isolation`)** — `PASS (1.1s)`: Verifies `PRBA` analyst cannot view or access `PRBB` resources (`HTTP 404`).
6. **Responsive Viewports & Axe WCAG (`360px - 1920px`)** — `PASS (6.4s)`: Verifies horizontal layout stability and **0 serious/critical Axe accessibility violations** across mobile through desktop breakpoints.
