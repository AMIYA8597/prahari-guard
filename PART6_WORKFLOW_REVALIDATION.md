# PRAHARI — Part 6 Critical Business Workflow Revalidation (`Milestone 5`)

**Execution date**: 2026-12-05 (Asia/Kolkata)
**Stack exercised**: Real FastAPI ASGI (`uvicorn`) + Real Next.js `16.5.0` BFF/UI + Live PostgreSQL `18.0` (`127.0.0.1:54322`, distinct `prahari_api` and `prahari_worker` least-privilege roles with RLS enabled and forced) + `/internal/jobs/tick` (`WorkerRuntime`) + Headless Chromium (`Playwright`)
**Mock boundaries explicitly noted**:
- Redis remained `BLOCKED` by `DOCKER_OFFLINE`; `FEATURE_STORE_IMPL="postgres"` and `Postgres` token revocation store were exercised instead.
- Malware AV engine (`ClamAV`) was absent (`SCAN_UNAVAILABLE`), exercising fail-closed `QUARANTINED` upload followed by authenticated Admin scan approval.
- Unmodified `backend/.venv` lacks `numpy`, `onnxruntime`, and `langgraph` (which live in `ai/.venv`), and `ai/artifacts/manifests/payer-lgbm-v1.manifest.json` has `"approval_state": "CALIBRATED"` rather than `"APPROVED"`. Live runtime behavior for `PAYER_MODEL_PROVIDER="onnx"` and AI drafting was verified both in default `backend/.venv` (fail-closed YAML + deterministic template fallback) and with `ai/.venv/Lib/site-packages` injected (`require_approved=True` vs `require_approved=False`).

---

## 1. End-to-End Workflow Validation Matrix

| Workflow | Description | Classification | Verified Evidence (`m5_results.json` / Chromium / PG18) |
| --- | --- | --- | --- |
| **W1** | Synthetic APP scam scoring (`/v1/customers`, `/v1/accounts`, `/v1/payments/score`) | **PASS** (ONNX fallback noted) | Signed Bank A machine request scored `48,000,000` paise -> `200`, `action="DELAY"`, `score=0.8699`. `backend/.venv` lacked `numpy` (`ai_payer_bridge_init_failed`) and fell back cleanly to `baseline_payer@1.0.0`. Separate verification with `ai/.venv/Lib/site-packages`: fails closed when `require_approved=True` (`approval_state: "CALIBRATED"`), activates `payer_app_risk@payer-lgbm-v1` (`is_onnx_active: True`, `score: 0.005464`, `LOW`) when `require_approved=False`. |
| **W2** | Mule account investigation & graph neighbourhood through BFF | **PASS** | `GET /api/proxy/v1/accounts` (`1` item), `/mule-profile` (`score=0.93`), `/graph/accounts/{id}/neighbourhood` (`1` node). |
| **W3** | Alert verification & manual case creation (`APP_VICTIM`) through BFF | **PASS** | Auto-created `PAYEE_MULE_RISK` alert (`01a246a8-c15b-7674-a495-2ac60b4ff0c0`) verified in `GET /api/proxy/v1/alerts`; manual escalation `POST /api/proxy/v1/cases` returned `201` (`CASE-000002`). |
| **W4** | Evidence upload, fail-closed quarantine, unapproved denial, admin approval, SHA-256 integrity download | **PASS** | `POST /api/proxy/v1/cases/{id}/evidence` -> `201` `QUARANTINED` (`SCAN_UNAVAILABLE`); `GET /download` -> `409`; `POST /admin/evidence/{id}:scan-result` (`approved: true`) -> `200 APPROVED`; `GET /download` -> `200` with exact byte + `sha256_match: true`. |
| **W5** | Golden-hour cross-bank fund tracing (`PRBA` -> outbox -> `WorkerRuntime` -> `PRBB` -> hold acceptance) | **PASS** | `POST /v1/complaints` (`202`) -> `POST /internal/jobs/tick` (`outbox_relayed: 8, jobs_claimed: 7, jobs_succeeded: 7, jobs_dead: 0`) -> trace `DONE` (`total_recoverable_paise=400000`). Bank A saw `0` Bank B recommendations; Bank B saw `1` and accepted -> hold `01a246a8-d078-772a-8b9b-6c9590c1d3fe`. |
| **W6** | Hold proposal, first approval, explanation intake, `CONTINUE_AND_REPORT` decision & notices | **PASS** | Analyst proposed hold `h2` (`201`), Nodal approved (`200`), recorded explanation (`201`, `UNDER_REVIEW`), decided `CONTINUE_AND_REPORT` (`200`, `CONTINUED_REPORTED`). |
| **W7** | Maker-checker, double-approval block, rejected-hold late-approve block | **PASS** | Nodal self-approval on own proposed hold `h1` blocked with **`422`** (after fixing `domain/holds.py` prefix bug); double-approve on `h2` blocked with **`409`**; late approve on rejected hold `h3` blocked with **`409`**. |
| **W8** | AI investigator narrative generation, RBAC write restriction, advisory boundary & human review | **PASS** | Human `ANALYST` denied `403` (`investigator:write_draft` restricted to AI/machine principal); signed `machine_a` generated `DRAFT` (`201`, deterministic fallback logged `langgraph_investigator_fallback`); hold count unchanged (`holds_unchanged: true`); `NODAL_OFFICER` approved draft -> **`APPROVED`** (`200`). |
| **W9** | Consortium anonymized signal sharing, cross-bank blind lookup & cluster aggregation | **PASS** | Bank A shared `MULE_CONFIRMED` HMAC net ID (`201`); Bank B looked up net ID -> **`CONFIRMED_MULE`** (`200`); post-tick hub read `/consortium/clusters` (`200`). |
| **W10** | Synthetic STR & NCRP compliance report generation & export | **PASS** | `COMPLIANCE_OFFICER` generated `STR` (`201`) & exported (`200`, keys checked), generated `NCRP` (`201`) for `CONTINUED_REPORTED` hold `h2` & exported (`200`). |
| **W11** | Admin session revocation -> stale JWT rejection | **PASS** | `POST /api/proxy/v1/admin/users/{analyst_a}:revoke-sessions` (`200`); subsequent `GET /v1/alerts` with Analyst A JWT rejected **`401`**. |
| **W12** | Cross-tenant isolation across API + PG18 RLS (`Bank B` reading `Bank A` resources) | **PASS** | Bank B queries for Bank A `case`, `hold`, `evidence/{id}/download`, and `graph/accounts/{id}/neighbourhood` all returned **`404`**. |
| **Worker & Audit** | Failed dead-letter job persistence & cryptographic `audit_log` hash chain | **PASS** | Enqueued unknown job kind `m5.unknown.dead_job` (`max_attempts=1`) -> `WorkerRuntime.tick_once()` moved it to `status='DEAD'` (`LookupError`); `PostgresInvestigatorRepository.verify_audit(tenant_id=t_a)` returned `ok=True`, `checked_count=18`. |
| **Browser UI** | Headless Chromium against Next.js `16.5.0` BFF + FastAPI + PG18 (`m5_browser.mjs`) | **PASS** | Logged in via `/signin`, rendered `/dashboard`, `/dashboard/investigations/{case_id}` (`CASE-000002`), `/dashboard/holds` (`CONTINUED`), `/dashboard/accounts/{account_id}` with **`errors: []`**, **`badResponses: []`**. |

---

## 2. Real Production Defects Discovered & Fixed During Live Revalidation

Live execution against PostgreSQL 18 (`prahari_api` + `prahari_worker` distinct DB roles) and Chromium exposed **four real production bugs** missed by prior mocked/unit suites:

1. **Outbox/Job `ON CONFLICT` Partial Index Predicate Mismatch (`workers_repo.py`) — FIXED**
   - *Symptom*: Calling `/internal/jobs/tick` raised `500 Internal Server Error` (`asyncpg.exceptions.InvalidColumnReferenceError: there is no unique or exclusion constraint matching the ON CONFLICT specification`).
   - *Root Cause*: SQLAlchemy's `tables.jobs.c.status.in_(("QUEUED", "RUNNING"))` bound `$16::VARCHAR, $17::VARCHAR` parameters in the `WHERE` predicate, whereas PostgreSQL's unique partial index `jobs_dedupe_active` uses literal strings `('QUEUED','RUNNING')`. PostgreSQL's planner rejects bound-parameter partial index inference.
   - *Fix*: Extracted `_JOBS_DEDUPE_WHERE = text("dedupe_key is not null and status in ('QUEUED','RUNNING')")` in `backend/src/prahari/adapters/db/repositories/workers_repo.py`.

2. **Cross-Bank Trace Worker Privilege / RLS Isolation Failure (`internal_jobs.py` & `trace_repo.py`) — FIXED**
   - *Symptom*: `trace.run` retried with `NoResultFound` on `prahari.complaints`, then silently traced `0` seed transactions (`visited_nodes=0`) under `/internal/jobs/tick`.
   - *Root Cause*: Two compounding issues invisible to superuser/stub tests: (a) `network_tx` cleared `app.tenant_id`, denying `complaints` (`tenant_id = prahari.current_tenant()`); (b) `get_worker_runtime()` reused `app.state.trace_repo` (and `cases_repo`, `holds_repo`, `consortium_repo`) previously cached by API handlers with the lower-privilege `prahari_api` engine lacking `network_read_txn` / `network_read_acct` policies.
   - *Fix*: Added `set_config('app.tenant_id', :tid, true)` for `tr.requested_by_tenant_id` after fetching the trace in `backend/src/prahari/adapters/db/repositories/trace_repo.py` (updating stub expectation in `tests/api/test_trace.py`), and updated `get_worker_runtime()` in `backend/src/prahari/api/v1/internal_jobs.py` to build worker repositories from `worker_engine` (`prahari_worker`).

3. **Hold First-Approver Maker-Checker Bypass (`domain/holds.py`) — FIXED**
   - *Symptom*: In W7, a `NODAL_OFFICER` proposing hold `h1` successfully self-approved it (`200 ACTIVE_AWAITING_EXPLANATION`).
   - *Root Cause*: `actor_from_principal` stores `proposed_by = "user:<uuid>"`, whereas `validate_first_approval()` and `validate_second_approval()` compared `str(approver_id) == h.proposed_by`. Tests in `test_holds.py` constructed fixtures without the `"user:"` prefix.
   - *Fix*: Added `_matches_actor_user()` checking `recorded in (raw, f"user:{raw}")` in `backend/src/prahari/domain/holds.py` and added regression test `test_hold_maker_checker_blocks_user_prefixed_actor_id` in `backend/tests/unit/test_holds_domain.py`. Verified post-fix: `poe check` passes `255/255` tests (`ruff` + `mypy --strict` clean on `143` files).

4. **Next.js BFF Readiness Proxy `400 Bad Request` (`web/src/app/api/proxy/[...path]/route.ts`) — FIXED**
   - *Symptom*: Live Chromium console logged `400 Bad Request` on `GET /api/proxy/health/ready` triggered by `/dashboard`.
   - *Root Cause*: `validateProxySegments` only whitelisted `/v1/*`.
   - *Fix*: Allowed read-only `GET`/`HEAD` requests to exact `/health/ready` while keeping authentication, CSRF checks, and traversal blocking intact. Rebuilt with `npm run check` (`0` errors, `28/28` Vitest) and `npm run build` (`28/28` static routes) and re-verified zero Chromium errors/bad responses.

5. **Deployment & ML Bridge Observation (Documented — No Architectural Rewrite Performed)**:
   - `backend/pyproject.toml` does not declare `numpy`, `onnxruntime`, or `langgraph`; therefore, running `backend/.venv` directly with `PAYER_MODEL_PROVIDER="onnx"` always logs `ai_payer_bridge_init_failed` / `langgraph_investigator_fallback` and runs deterministic baseline models unless run alongside `ai/.venv` dependencies AND `require_approved=False` (since `payer-lgbm-v1.manifest.json` has `approval_state: "CALIBRATED"`).
