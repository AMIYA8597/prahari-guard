# PART 6 — Milestone 4: Full Backend, AI/ML, and Frontend Regression Report

- **Date**: 2026-12-06 (IST)
- **Status**: **PASS (PostgreSQL Live & Non-Docker Suites) / BLOCKED (2 Live Redis Tests due to `DOCKER_OFFLINE`)**

---

## 1. Regression Scorecard vs. Part 5 Baseline

| Suite / Check | Part 5 Baseline | Part 6 Re-Run | Delta & Explanation | Classification |
| --- | --- | --- | --- | --- |
| Backend `ruff format --check` | `219` files | `220` files | `+1` file (`tests/integration/test_m2_db_boundaries.py`) | **PASS** |
| Backend `ruff check` | Clean | Clean (`All checks passed!`) | No regressions | **PASS** |
| Backend `mypy --strict src` | `143` files | `143` files | Zero errors; includes `workers_repo.py` & `consortium_repo.py` fixes | **PASS** |
| Backend `bandit -r src -q` | `0` issues | `0` issues | Clean | **PASS** |
| Backend `pip-audit` | `0` vulns | `No known vulnerabilities found` | Clean | **PASS** |
| Backend default pytest (`poe cov`) | `254` passed (`28` deselected) | `254` passed (`32` deselected) | `+4` deselected = 4 new integration tests in `test_m2_db_boundaries.py` | **PASS** |
| Backend overall coverage | `85.87%` | `85.87%` (`11,133` stmts, `1,670` branches) | Meets `>= 85%` gate | **PASS** |
| Backend domain coverage | `93.39%` | `94.10%` (`2,030` stmts, `496` branches) | `+0.71%` (strictly `>= 90%`) | **PASS** |
| Backend E2E scenarios (`poe test-e2e`) | `3` passed | `3` passed (`5.38s`) | Unchanged | **PASS** |
| Backend perf (`poe perf`) | `1` passed | `1` passed (`5.89s`) | Unchanged | **PASS** |
| Backend live DB/Redis (`-m "integration or redis"`) | `24` `NOT_RUN_ENV` | **26 passed (PG18)**, **2 skipped (Redis)** | Fixed 2 repo bugs + test fixtures, added 4 M2 boundary tests; Redis remains blocked | **PASS** (PG18) / **BLOCKED** (Redis) |
| OpenAPI contract (`poe openapi`) | `89` paths, `99` ops, `177` schemas | `89` paths, `99` ops, `177` schemas | Exact match | **PASS** |
| AI/ML `ruff` & `bandit` | Clean | Clean (`0` issues) | Unchanged | **PASS** |
| AI/ML `pytest` | `41/41` passed | `41/41` passed (`131.29s`) | Includes ONNX/SHAP, PyG GNN, RAG, LangGraph security | **PASS** |
| AI/ML artifact SHA-256 verification | JSON calibrators + ONNX manifest | Bit-for-bit match on all 3 manifests (`payer-lgbm-v1`, `mule-hybrid-v1`, `mule-xgb-tabular-v1`) | Verified via `hashlib.sha256` | **PASS** |
| Frontend `gen:api` + `tsc` | `0` errors | `0` errors | Regenerated `openapi.d.ts` cleanly | **PASS** |
| Frontend `eslint --max-warnings=0` | `0` warnings | `0` errors, `0` warnings | Enforces Next 16 React 19 compiler rules | **PASS** |
| Frontend `vitest` | `28/28` (`6` files) | `28/28` (`6` files) | Updated for Zod 4 (`4.6.7`) | **PASS** |
| Frontend `next build` | `29/29` static (`15.5.29`) | `28/28` static + `9` dynamic = `37` routes (`16.5.0` Turbopack) | Upgraded Next 15 -> 16.5.0; migrated `middleware.ts` -> `proxy.ts` | **PASS** |
| Frontend Playwright + Axe | `6/6` passed (`26.5s`) | `6/6` passed (`29.2s`) | Executed on Next 16.5.0 + Zod 4.6.7 + `proxy.ts` | **PASS** |
| Frontend `npm audit --omit=dev` | `3` advisories (`1 mod, 2 high`) | **0 vulnerabilities** | Remediated in Milestone 3 | **PASS** |

---

## 2. Post-Milestone 5 Final Re-Run Addendum

Following live bug fixes applied in Milestone 5 (`domain/holds.py`, `workers_repo.py`, `trace_repo.py`, `internal_jobs.py`, `web/src/app/api/proxy/[...path]/route.ts`) and Milestone 10 (`test_m2_db_boundaries.py`), full verification suites were re-executed:

- **Backend**: `ruff format --check` (`220` files clean), `ruff check` (clean), `mypy --strict src` (`143` files clean), `uv run poe cov` (**`255 passed`**, `32` deselected, **`85.89%`** total coverage; `+1` test = `test_hold_maker_checker_blocks_user_prefixed_actor_id`), `pytest --cov=prahari.domain --cov-fail-under=90 tests/unit tests/property tests/security` (**`93.71%`**, `101 passed`), `uv run pytest -m "integration or redis" -v` (**`26 passed, 2 skipped`** against PG18 `:54322`), `poe test-e2e` (**`3 passed`**), `poe perf` (**`1 passed`**).
- **Frontend**: `npm run check` (`0` TS/ESLint issues, `28/28` Vitest), `npm run build` (`28/28` static + `9` dynamic routes), `npm run test:e2e` (**`6/6` Playwright Chromium**, `44.8s`).
