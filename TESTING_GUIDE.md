# PRAHARI Testing Guide

| Subsystem | Test Command (PowerShell) | Scope Covered |
| --- | --- | --- |
| **Backend Lint, Type & Unit/API/Security Suite** | `Set-Location backend; uv run poe check` | `ruff`, `mypy --strict src`, unit, property, API, Schemathesis fuzz, and security unit tests (`test_ai_payer_bridge.py`, `test_transaction_concurrency.py`, `test_resilience_and_observability.py`, `test_reconciled_contracts.py`). |
| **Backend Coverage Gates** | `Set-Location backend; uv run poe cov` | Enforces `>= 85%` overall coverage and `>= 90%` on `prahari.domain`. |
| **Backend Scenarios & Perf** | `Set-Location backend; uv run poe test-e2e; uv run poe perf` | Deterministic 3-bank E2E scenarios (`digital_arrest`, `mule_ring`, `kirana_fp_guard`) + `T-PAY-13` p95 < 30 ms scoring SLA. |
| **Live Locust HTTP Load Test** | `Set-Location backend; uv run python ..\scripts\run_live_load_test.py` | 7 endpoint latency baselines + 20-user concurrent Locust scoring benchmark (`evidence/locust_scoring_stats.csv`). |
| **Backend Live Postgres & Redis** | `Set-Location backend; uv run poe test-int` | Live Supabase Postgres RLS, triggers, SQL migrations, and Redis (`requires Docker Desktop`). |
| **AI/ML Suite & Evaluation** | `Set-Location ai; uv run pytest; uv run python -m ai.scripts.evaluate_all` | Model parity, ONNX inference latencies, RAG retrieval, prompt injection detection, backend bridge. |
| **Frontend Static, Unit & Build** | `Set-Location web; npm run check; npm run build` | `tsc`, `eslint --max-warnings=0`, `vitest` (`contracts.test.ts`, `security.test.ts`, etc.), production Next build. |
| **Full-Stack Browser E2E** | `Set-Location web; npm run test:e2e` | Playwright Chromium Journeys A–G against real FastAPI server + responsive viewports + Axe WCAG accessibility scans. |
