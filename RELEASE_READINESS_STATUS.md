# PRAHARI Final Release Readiness Status

- **Decision Date**: 2026-12-05
- **Overall Classification**: **CONDITIONAL GO — Approved strictly for restricted synthetic / research demonstration; NOT APPROVED for live financial production.**
- **Regulatory & Real-World Boundary**: PRAHARI remains a simulation and research platform. It must not claim live UPI connectivity, real bank customer PII access, real account freezing, fund reversal, or live interbank intelligence exchange.

---

## 1. Gate Matrix

| Gate | Status | Evidence / Rationale |
| --- | --- | --- |
| **G1 — Scope Freeze & Boundaries** | **PASS** | `PRODUCT_SCOPE.md`, `SYSTEM_CAPABILITIES.md`, `SYSTEM_LIMITATIONS.md`, `INTEGRATION_DECISIONS.md` |
| **G2 — Architecture & OpenAPI Contract Sync** | **PASS** | `docs/openapi.json` (`89` paths, `99` ops, `177` schemas), `web/src/types/api/openapi.d.ts`, `test_reconciled_contracts.py` (`2/2`), `contracts.test.ts` (`4/4`) |
| **G3 — Backend Code Quality & Coverage** | **PASS** | `ruff` & `mypy --strict src` (`143` files) clean; `254` default tests + `3` E2E + `1` perf passed; coverage **85.87% overall**, **93.39% domain** |
| **G4 — AI/ML Integration & Portability** | **PASS** | `ai/` pytest **41/41 passed**; ONNX bridge verified (`p95 = 2.120 ms` CPU); zero `pickle` artifacts; RAG `hit@k = 1.0`; injection detection `1.0` |
| **G5 — Frontend & Full-Stack Browser E2E** | **PASS** | `npm run check` (`28/28`), `npm run build` (`29` routes), Playwright E2E **6/6 passed** (`0` serious/critical Axe violations) |
| **G6 — Performance & Load Baseline (In-Memory HTTP)** | **PASS** | 7 HTTP endpoints measured (`p95 <= 4.304 ms`); Locust **593/593** HTTP 200 (`0%` failure, `77.60 req/s`) |
| **G7 — Security SAST, Secrets & SBOM** | **PASS (Partial Open Findings)** | `bandit` `0` issues (`backend` + `ai`), `pip-audit` `0` vulns, `gitleaks` `0` leaks, CycloneDX SBOM (`1131` components); **3 open npm advisories** (`next`/`postcss`, `zod`) documented in `OPEN_SECURITY_RISKS.md` |
| **G8 — Live Postgres RLS & Container Build Verification** | **BLOCKED (`NOT_RUN_ENV`)** | Docker Desktop (`com.docker.service`) is stopped on this Windows 11 host (requires admin elevation); **24 live DB/Redis tests** (`uv run poe test-int`) and `docker build` could not execute locally. |

---

## 2. Mandatory Exit Criteria Before Production / Pilot Promotion

1. Execute `uv run poe test-int` (`24` Postgres/RLS/Redis tests) cleanly against containerized PostgreSQL (`supabase/migrations/` 1–16) and Redis in Docker CI or elevated host.
2. Execute `docker compose --profile app build` and runtime container smoke probes for both `api` and `web` services.
3. Remediate open `web/` supply-chain advisories (`next@16.5.0+` / `zod@4.6.7+`), provision managed `clamd` + KMS/Vault, enforce `ENV=prod` (`REQUIRE_PRIVILEGED_MFA=true`, TLS/WAF), and complete external VAPT.
