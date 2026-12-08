# PART 6 — Milestone 0: Evidence Verification Matrix

- **Verification Date**: 2026-12-06 (IST)
- **Last Code/Test Edit Observed**: `2026-12-06 00:00:26` (`backend/tests/unit/test_resilience_and_observability.py`)
- **Latest Part 5 Evidence Timestamp**: `2026-12-06 00:15:23` (`evidence/final_verification_summary.json`, `FINAL_PROJECT_REPORT.md`)

---

## 1. Artifact Freshness & Authenticity Audit

| Claim / Metric | Artifact Path | Artifact Timestamp | After Final Code Edit? | Intended Functionality Actually Exercised? | Documented Limitations / Discrepancies |
| --- | --- | --- | --- | --- | --- |
| Backend summary (`254` default, `3` e2e, `1` perf, `85.87%` cov, `93.39%` domain) | `evidence/final_verification_summary.json`, `backend/.coverage` | `2026-12-06 00:15:23` / `00:10:37` | **Yes** (after `00:00:26`) | **Partial** — exercises domain, policy, crypto, API fakes, Schemathesis, and security unit suites; uses stub engines/fakes for DB & Redis | `24` live Postgres/Redis tests (`integration` + `redis`) not executed; `poe test-int` command cited in docs actually runs `55` (`integration or api`) and omits `redis`-only `test_t_feat_05` |
| Backend quality (`143` mypy files, `219` ruff files, `bandit`, `pip-audit`) | `evidence/final_verification_summary.json`, `FINAL_SECURITY_REGRESSION_REPORT.md` | `2026-12-06 00:15:23` / `00:07:19` | **Yes** | **Yes** (static checks on actual source) | Must be independently re-run in Milestone 4 |
| OpenAPI contract (`89` paths, `99` ops, `177` schemas) | `docs/openapi.json` | `2026-12-05 23:23:19` | **Yes** (no API schema edits after `23:23:19`) | **Yes** (`backend/scripts/export_openapi.py`) | Matches `openapi.json` directly |
| AI/ML evaluation (`41/41`, ONNX `p50=1.434`, `p95=2.120`, `p99=2.406`, RAG `1.0`, injection `1.0`) | `evidence/ml_full_evaluation_summary.json`, `ai/artifacts/reports/full_evaluation_summary.json` | `2026-12-05 23:39:30` | **Yes** (`ai/` code unchanged after `23:41:51` test edit) | **Yes** (executes real ONNX Runtime, TreeSHAP, PyG, ScamWorld, RAG, LangGraph guardrails) | Synthetic ScamWorld splits are small (`n=3309`/`26` pos payer; `n=109`/`9` pos mule). `payer_ablation.onnx_max_abs_diff` (`8.06e-08`) vs `onnx_export_verification.max_abs_diff` (`8.75e-08`) differ slightly across sub-sections. |
| Frontend static, Vitest (`28/28`), Next build, Playwright (`6/6`), Axe (`0` violations) | `web/.next/BUILD_ID`, `web/test-results/.last-run.json`, `web/playwright-report/index.html`, `E2E_TEST_REPORT.md` | `2026-12-06 00:13:51` / `00:14:34` / `00:15:23` | **Yes** (latest `web/` edit `2026-12-05 23:53:30`) | **Partial** — real Chromium + real Next.js BFF + real FastAPI, **but** `web/e2e/support/run_e2e_backend.py` injects in-memory repositories (`FakeAuthRepository`, `InMemoryCasesRepository`, etc.), not Postgres/Redis | `app-path-routes-manifest.json` has `37` route entries vs `29` reported from `next build` summary; must confirm exact `next build` route count in Milestone 4. |
| HTTP Baseline (`7` endpoints `< 4.8 ms` p99) | `evidence/perf_baseline_results.json` | `2026-12-06 00:02:49` | **Yes** | **Loopback HTTP only** — real Uvicorn TCP on `127.0.0.1:8019`, but backed by `InMemoryFeatureStore` and in-memory repos | Limitation is documented in `PERFORMANCE_BASELINE.md`; `FINAL_PROJECT_REPORT.md` headline refers to "Live Load", which could mislead if DB latency is assumed included. |
| Locust Load Test (`593/593`, `77.60 req/s`, `p50=200ms`, `p95=300ms`, `p99=350ms`) | `evidence/locust_scoring_stats.csv`, `evidence/locust_scoring_stats_history.csv` | `2026-12-06 00:02:49` | **Yes** | **Loopback HTTP only** — real Locust signing & HMAC verification on `POST /v1/payments/score`, single Uvicorn worker, in-memory stores | Documented in `LOAD_TEST_REPORT.md`; excludes Postgres `asyncpg` & Redis Lua network/lock latency. |
| CycloneDX SBOM (`1,131` components) | `evidence/sbom.cdx.json` (also `docs/sbom.cdx.json`) | `2026-12-06 00:06:37` (`docs/`: `22:07:40`) | **Yes** (for `evidence/`) | **Yes** (`scripts/generate_sbom.py` parses `backend/uv.lock`, `ai/uv.lock`, `web/package-lock.json`) | Duplicate stale `docs/sbom.cdx.json` exists from `22:07:40`. |
| Gitleaks (`0` leaks) | `FINAL_SECURITY_REGRESSION_REPORT.md` | `2026-12-06 00:07:19` | **Yes** | **Needs re-run** — no raw JSON Gitleaks artifact saved under `evidence/`, and working tree has uncommitted files not scanned by commit history alone. | Will run Gitleaks on both git history and working tree in Milestone 6. |
| `npm audit --omit=dev` (`3` advisories) | `OPEN_SECURITY_RISKS.md`, `FINAL_SECURITY_REGRESSION_REPORT.md` | `2026-12-06 00:07:19` | **Yes** | **Yes** (`npm audit` cited `next`/`postcss` and `zod`) | Exact CVE/GHSA IDs and dependency paths not yet recorded; to be audited in Milestone 3. |

---

## 2. Milestone 0 Classification Summary (Baseline Audit)

Per Section 2 verification rules, no Part 5 claim is certified `PASS` until independently re-executed in Milestones 1–8. Prior to re-execution:
- **Existing Artifacts Verified Present & Fresh (Relative to Part 5 Final Code)**: `docs/openapi.json`, `evidence/final_verification_summary.json`, `evidence/ml_full_evaluation_summary.json`, `evidence/perf_baseline_results.json`, `evidence/locust_scoring_stats.csv`, `evidence/sbom.cdx.json`, `web/.next/BUILD_ID`, `web/test-results/.last-run.json`.
- **Unverified / Unexecuted Claims in Part 5**:
  1. All `24` live PostgreSQL & Redis integration tests (`23` `integration` + `1` `redis`-only).
  2. Container image builds (`backend/Dockerfile`, `web/Dockerfile`) and `docker compose --profile app` runtime integration.
  3. Live DB/Redis performance, concurrency, RLS, audit-chain tampering, outbox delivery, and backup/restore execution.
  4. Exact remediation feasibility for the `3` open `web/` production dependency advisories.
