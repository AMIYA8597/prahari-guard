# PRAHARI Final Project Report — Part 5 Integrated System

- **Project**: PRAHARI (AI-Assisted APP Scam & Mule Intelligence Research Platform)
- **Completion Date**: 2026-12-05
- **Final Release Disposition**: **CONDITIONAL GO — Restricted Synthetic Research Demonstration** (`NOT_RUN_ENV (DOCKER_OFFLINE)` blocks live Postgres/Redis integration & container build verification on this host).

---

## 1. Executive Summary of Integrated Capabilities

Across Milestones 0–15, all four subsystems were integrated and verified without architectural rewrites:

1. **Part 1 — Modular Monolith Backend (`backend/`, `supabase/`)**: FastAPI + asyncpg + SQLAlchemy 2.0 Core across 16 ordered Supabase SQL migrations (`FORCE RLS`, hash-chained append-only `audit_log`, maker-checker debit holds, golden-hour fund tracing, transactional outbox, and evidence file quarantine). Part 5 reconciled **11 missing endpoints** cleanly into `docs/openapi.json` (`89` paths, `99` operations, `177` component schemas).
2. **Part 2 — AI/ML & Grounded Investigator (`ai/`)**: LightGBM/XGBoost/MLP ONNX models (`PAYER_MODEL_PROVIDER=onnx`), PyTorch Geometric hybrid mule graph models, JSON-only calibrators with SHA-256 verification, and `GroundedInvestigatorAgent` RAG pipeline bridged into FastAPI via `AiPayerModelBridge` and `application/investigator/generator.py` with fail-closed YAML/template fallback.
3. **Part 3 — Analyst Console & BFF (`web/`)**: Next.js 15 App Router with strict TypeScript contracts (`npm run gen:api`), BFF `httpOnly` cookie `/api/auth/session` + CSRF-guarded `/api/proxy/[...path]`, Cytoscape graphs + accessible fallback tables, Alert-to-Case promotion, Evidence Quarantine upload/approval/download, AI Draft generation, Trace & Reporting directories, and tenant-filtered Admin User / Session Revocation UI.
4. **Part 4 — Security & Privacy**: Mandatory PII log redaction (`redact_pii_processor`), blind-indexed identifier normalization (`IFSC:account_number`), AES-256-GCM encryption, E2E token revocation & quarantine enforcement, `bandit` (`0` issues), `pip-audit` (`0` vulns), `gitleaks` (`0` leaks), and CycloneDX SBOM (`evidence/sbom.cdx.json`).

---

## 2. Final Verification Scorecard (Executed Post-Final-Edit)

- **Backend**: `ruff` & `mypy --strict` (`143` files) clean; `254` default tests + `3` 3-bank E2E scenarios + `1` perf test passed (**258 executed tests passing**); **85.87%** overall coverage, **93.39%** domain coverage; `bandit` `0` issues; `pip-audit` `0` vulns; `24` live Postgres/Redis tests (`poe test-int`) marked `NOT_RUN_ENV (DOCKER_OFFLINE)`.
- **AI/ML**: `ruff` & `bandit` clean (`0` issues); **41/41** pytest passing; ONNX CPU single-row latency **p50 = 1.434 ms, p95 = 2.120 ms, p99 = 2.406 ms**; RAG `hit_at_k = 1.0`; Investigator injection detection `1.0`.
- **Frontend & Browser E2E**: `tsc` (`0` errors), `eslint` (`0` warnings), **28/28** Vitest passing, `next build` (**29/29** routes), **6/6** Playwright Chromium E2E journeys passing (`26.5 s`, zero serious/critical Axe accessibility violations); `npm audit --omit=dev` tracks 3 open breaking-major advisories (`next`/`postcss`, `zod`).
- **Live Load & Supply Chain**: **593/593** concurrent Locust requests succeeded (`77.60 req/s`, `0` failures); **7/7** baseline HTTP endpoints `< 4.8 ms` p99; **1131** SBOM components generated; **0** repository secrets leaked.

---

## 3. Evidence & Deliverable Index

- **Scope & Architecture**: `PRODUCT_SCOPE.md`, `SYSTEM_CAPABILITIES.md`, `SYSTEM_LIMITATIONS.md`, `INTEGRATION_DECISIONS.md`, `FINAL_SYSTEM_ARCHITECTURE.md`, `docs/architecture/*.mmd`
- **Contracts & Data Flows**: `API_CONTRACT_INVENTORY.md`, `DATA_FLOW_INVENTORY.md`, `ML_EVALUATION_REPORT.md`, `docs/openapi.json`
- **Performance, Resilience & Ops**: `PERFORMANCE_BASELINE.md`, `LOAD_TEST_REPORT.md`, `PERFORMANCE_OPTIMIZATION_LOG.md`, `RESILIENCE_TEST_REPORT.md`, `FAILURE_MODE_MATRIX.md`, `RECOVERY_PROCEDURES.md`, `OBSERVABILITY.md`, `METRICS_CATALOG.md`, `LOGGING_POLICY.md`, `TROUBLESHOOTING.md`
- **Deployment, Demo & Security**: `DEPLOYMENT_GUIDE.md`, `web/Dockerfile`, `docker-compose.yml`, `DEMO_ENVIRONMENT.md`, `SYNTHETIC_DATA_DICTIONARY.md`, `DEMO_SCENARIOS.md`, `DEMO_RESET_PROCEDURE.md`, `FINAL_SECURITY_REGRESSION_REPORT.md`, `OPEN_SECURITY_RISKS.md`
- **Release & Raw Artifacts**: `E2E_TEST_REPORT.md`, `RELEASE_READINESS_STATUS.md`, `evidence/{perf_baseline_results.json,locust_scoring_stats.csv,sbom.cdx.json,final_verification_summary.json}`
