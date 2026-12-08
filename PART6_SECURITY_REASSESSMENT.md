# PRAHARI — Part 6 Security Reassessment (`Milestone 6`)

**Assessment Date**: 2026-12-05 (Asia/Kolkata)
**Scope**: Application authentication, session/cookie/CSRF protections, RBAC & maker-checker separation of duties, cross-tenant IDOR & Postgres 18 RLS enforcement, input validation/injection/headers/CORS/rate-limiting/idempotency, and AI/ML model + RAG security across live PG18 (`127.0.0.1:54322`), FastAPI, Next.js `16.5.0` BFF, and `ai/.venv`.

---

## 1. Security Control Verification Matrix

| Area | Control Verified | Method | Classification | Measured Outcome & Evidence |
| --- | --- | --- | --- | --- |
| **9.1 Authentication & Sessions** | Forged/tampered JWT rejection | Live FastAPI (`:8027`) | **PASS** | HS256 wrong-secret token rejected **`401`**. |
| **9.1 Authentication & Sessions** | Expired JWT rejection | Live FastAPI (`:8027`) | **PASS** | Expired JWT (`exp = now - 120s`) rejected **`401`**. |
| **9.1 Authentication & Sessions** | Admin session revocation -> stale JWT rejection | Live M5 (`:8025` + PG18) | **PASS** | Post-`revoke-sessions`, API returned **`401`** (`PostgresTokenRevocationStore`). Note: Redis revocation path **`BLOCKED`** (`DOCKER_OFFLINE`). |
| **9.1 Authentication & Sessions** | HMAC nonce replay & body tampering | Live FastAPI (`:8027`) + `backend/tests/security` | **PASS** | First signed `GET` -> `200`; replayed nonce -> **`401`**; modified body after signing -> **`401`**. |
| **9.1 Authentication & Sessions** | BFF cookie isolation & CSRF | Live Next.js `16.5.0` (`:3027`) | **PASS** | `/api/auth/session` set `HttpOnly` + `SameSite` cookies without returning raw `access_token` in JSON; cross-origin `POST` (`Origin: https://evil.example`) to `/api/proxy/v1/cases` rejected **`403`**. |
| **9.2 Authorization & Isolation** | Role escalation blocks | Live FastAPI (`:8027`) | **PASS** | `AUDITOR` `POST /v1/holds` -> **`403`**; `BANK_ADMIN` `POST /v1/admin/models` -> **`403`** (`PLATFORM_ADMIN` required). |
| **9.2 Authorization & Isolation** | Hold Maker-Checker SoD (**Part 6 Fix**) | M5 live + `test_holds_domain.py` | **PASS (Fixed)** | Previously bypassed when `proposed_by = "user:<uuid>"` (`validate_first_approval` compared unprefixed UUID). Fixed via `_matches_actor_user` in `domain/holds.py`; Nodal self-approval now returns **`422`**. |
| **9.2 Authorization & Isolation** | Cross-tenant IDOR / BOLA (`404`) + PG18 RLS | Live M2 + M5 (`PG18`) | **PASS** | Bank B requests to Bank A case, hold, evidence download, graph neighbourhood returned **`404`**; `FORCE RLS` verified on 35 tenant tables + 4 `SECURITY DEFINER` functions with `search_path = ''`. |
| **9.2 Authorization & Isolation** | Worker vs API role separation (**Part 6 Fix**) | Live M5 (`/internal/jobs/tick`) | **PASS (Fixed)** | Fixed `get_worker_runtime()` caching API-role repos and `trace_repo.execute_trace` scoping `complaints` cleanly via `app.tenant_id` inside `network_tx`. |
| **9.3 API Hardening & Injection** | Strict schema (`extra="forbid"`) & parameterized SQLi | Live FastAPI (`:8027`) | **PASS** | Unexpected JSON field -> **`422`**; SQLi + `<script>alert(1)</script>` stored safely as parameterized data (`201`). |
| **9.3 API Hardening & Injection** | Security Headers & CORS | Live `:8027` + `:3027` | **PASS** | API emits `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`; Next.js emits `Content-Security-Policy` + `X-Content-Type-Options: nosniff`; untrusted `Origin` omitted from `Access-Control-Allow-Origin`. |
| **9.3 API Hardening & Injection** | Idempotency conflict & Rate limiter (`429`) | Live FastAPI (`:8027`) | **PASS** | Reused `Idempotency-Key` with altered payload -> **`409`**; 35-request burst at `RATE_LIMIT_DEFAULT_PER_SEC=10` returned `15` **`429`** responses. |
| **9.3 Security Suite Regression** | `backend/tests/security` + `test_trace_domain.py` | `pytest -q` | **PASS** | **`25/25`** passed (`test_api_hardening`, `test_audit_privacy`, `test_db_security`, `test_evidence_files`, `test_identity_authz`, `test_pentest_scenarios`, `test_trace_domain`). |
| **9.4 AI & Graph Security** | Prompt injection & unauthorized action firewall | `ai/.venv` (`m6_ai_security.py`) | **PASS** | `scan_for_injection` caught `['ignore_instructions']`; `scan_for_unauthorized_action_request` caught `['release_hold']`; `run_investigator_benchmark` -> `injection_detection_rate: 1.0`, `draft_warning_rate: 1.0`. |
| **9.4 AI & Graph Security** | ONNX SHA-256 integrity verification | `ai/.venv` (`m6_ai_security.py`) | **PASS** | Tampered `.onnx` artifact rejected fail-closed (`tampered_onnx_loaded: false`, `ONNX artifact checksum mismatch`). |
| **9.4 AI & Graph Security** | Evidence quarantine fail-closed & AV daemon | Live M5 + `SEC-OPEN-03` | **PASS (Quarantine) / BLOCKED (ClamAV)** | Absent `clamd` quarantined upload (`409` download blocked until admin scan approval); networked `clamd` remains unprovisioned locally. |
| **9.4 Infrastructure Controls** | Redis rate-limiter & revocation path; Container runtime hardening | Live Redis / Docker checks | **BLOCKED** | Blocked by `DOCKER_OFFLINE` (`com.docker.service` stopped; WSL2 kernel missing). In-memory/PG fallbacks exercised instead. |
