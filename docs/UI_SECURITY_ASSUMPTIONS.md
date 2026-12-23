# PRAHARI — UI Security Assumptions & Part 4 Handoff (UI Milestone 14)

> **Release Readiness Disclaimer:** Part 3 (Frontend UI) has completed functional, responsive, accessibility, and integration verification against FastAPI. **PRAHARI must not be considered production-ready until Part 4 security scrutiny, live multi-tenant Postgres RLS/penetration testing, and deployment hardening are completed.**

## 1. Trust Boundaries & Browser Authority Model

| Concern | Frontend Responsibility (`web/`) | Authoritative Enforcement (Part 1 Backend / Supabase) |
| --- | --- | --- |
| **RBAC / Role Permissions** | `PermissionGate` and `hasPermission()` (`web/src/lib/permissions/rbac.ts`) hide or disable unpermitted controls purely for operator ergonomics. | FastAPI `require(Permission.*)` (`backend/src/prahari/api/security.py`) enforces permissions server-side on every request and returns `403` with problem code `forbidden`. |
| **Multi-Tenant Isolation** | Displays active `tenant_id` / bank code (`PRBA`, `PRBB`, etc.) and invalidates cached queries on context switches. | Postgres `tenant_tx()` + RLS (`app.tenant_id`) enforces strict cross-tenant isolation (`404` on foreign tenant object IDs — verified in Journey F). |
| **Authentication Tokens** | `/api/auth/session` verifies the submitted JWT or Supabase session against `GET /v1/me` and stores the access token in an `HttpOnly`, `SameSite=Lax` cookie (`prahari_access_token`). No `localStorage` or `sessionStorage` JWT persistence. | FastAPI validates JWT signature (Supabase JWKS ES256/RS256 or configured HMAC) and active membership lookup on every call. |
| **Client Env & Secrets** | Only `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY`, `NEXT_PUBLIC_API_BASE_URL`, `NEXT_PUBLIC_APP_ENV`, and `NEXT_PUBLIC_ENABLE_*` flags exist in client code. Bundle scan of `web/.next/static` confirmed **0** occurrences of `SERVICE_ROLE`, `PII_ENCRYPTION`, or `BLIND_INDEX`. | Backend holds `PII_ENCRYPTION_KEYS`, `BLIND_INDEX_KEY`, DB credentials, and optional LangGraph/LLM keys strictly server-side. |
| **PII & Audit Integrity** | Displays masked identifiers by default (`*****`) and renders `audit_log` hash-chain verification results (`POST /v1/audit:verify`) read-only. | AES-256-GCM encryption + blind index lookup + append-only DB triggers enforced in Part 1. |
| **AI Investigator Outputs** | Every AI draft, recommendation, and statutory draft preview displays `[DRAFT — NON-BINDING]` / synthetic disclaimer banners; approval/rejection requires explicit confirmation and human operator credentials. | Grounded citation validation (`422 unknown_evidence`), maker-checker STR/hold separation, and `investigator:review_draft` enforced server-side. |
| **Post-sign-in redirects** | `sanitizeNextPath()` (`web/src/lib/security/safe-redirect.ts`) accepts `next` only if it parses to the same origin; backslashes, control characters, `//host` and absolute URLs fall back to `/dashboard` (sign-in and MFA pages). | Not applicable (client navigation only). |
| **API path construction** | Route params are interpolated only through `apiPath` (`web/src/lib/api/path.ts`), which URI-encodes each value as one segment and refuses missing values, so a crafted URL param cannot retarget another endpoint. | Backend validates path parameters (UUIDs) and scopes every object by tenant. |
| **Session cookies** | With `NODE_ENV=production` the session and tenant cookies are always `Secure` (not inferred from `X-Forwarded-Proto`). | — |
| **AI draft provenance** | Drafts composed or edited in the browser are saved as `model=analyst-composed:evidence-template`; only `drafts:generate` (server-side) records a model name. | `ai_drafts.model` / `prompt_version` are stored and audited as submitted. |

## 2. Explicit Assumptions Requiring Part 4 Security Scrutiny

1. **HttpOnly Cookie vs CSRF Posture on Next Route Handlers** (*Resolved:* all API calls now go through the `/api/proxy/[...path]` BFF with same-origin Origin/Referer CSRF checks; the browser never receives the token. Tested in `web/tests/security.test.ts`):
   - `/api/auth/session` uses `SameSite=Lax` + `HttpOnly` (`Secure` in production) to store `prahari_access_token`, and client mutations communicate directly with FastAPI using `Authorization: Bearer ...` + `Idempotency-Key` hydrated via `/api/auth/session` `GET`.
   - **Part 4 Review Item:** Confirm CORS allowlist on FastAPI (`CORS_ALLOWED_ORIGINS`), verify `/api/auth/session` `GET` only serves same-origin requests, or move all mutating API calls through a dedicated server-side BFF proxy if zero token exposure to client JS memory (`useAuth()` React state) is required by bank InfoSec policy.
2. **Cookie Header Readback Risk vs BFF Proxy** (*Resolved:* `/api/auth/session` no longer returns `access_token`; the BFF proxy reads the `HttpOnly` cookie server-side, and a per-request nonce CSP is applied. The text below describes the original design):
   - Currently `/api/auth/session` returns the active token in JSON (`session.access_token`) over same-origin TLS so the browser can attach `Authorization: Bearer ...` directly to FastAPI (`api_base_url`). Any XSS flaw in browser JS could read `access_token` from in-memory React state.
   - **Part 4 Hardening Recommendation:** Replace direct browser-to-FastAPI Bearer calls with an authenticated Next.js `/api/proxy/[...path]` BFF route that reads `prahari_access_token` exclusively from the `HttpOnly` cookie on the server, plus enforce a strict nonce-based Content-Security-Policy (CSP) removing `unsafe-inline`/`unsafe-eval` and prohibiting `dangerouslySetInnerHTML`.
3. **XSS & Untrusted Free-Text Fields:**
   - Investigation notes, alert rationale strings, AI draft narratives, and notice templates render strictly via React text nodes (no `dangerouslySetInnerHTML`), and Zod (`z.string().max(...)`) bounds client form inputs. Part 4 should still verify CSP headers (`next.config.ts` / reverse proxy) and fuzz XSS payloads stored in notes/evidence.
4. **Demo Auth Mode Gate (`NEXT_PUBLIC_APP_ENV`):**
   - `/signin` shows direct JWT/API-key/Supabase tabs cleanly labeled for environment posture. Production builds must disable any seeded demo shortcuts, disallow `DEV` scenario endpoints (`ENV=prod` already unmounts `/v1/dev/*`), and bind Supabase MFA/SSO policies (`AAL2`) before live bank traffic.
5. **Rate Limiting & Replay Protection:**
   - Every mutating UI request sends a unique `Idempotency-Key` header. Part 4 should test duplicate click storms, stale optimistic-locking `version` races (`409 conflict`), and API rate-limit UX behavior (`429`).
6. **Artifact Directory Read Access (`/api/ai-artifacts`):**
   - `web/src/lib/artifacts/load-ai-reports.ts` reads allowlisted static JSON files (`ai/artifacts/reports/*.json`, `ai/artifacts/manifests/*.manifest.json`) using fixed paths (no user-controlled path traversal). Verify deployment packaging only mounts sanitized synthetic/eval metrics in production.

## 3. Clean-State & Dead-Control Verification (Milestone 14)
- Verified `web/.next/static/` contains zero occurrences of `SERVICE_ROLE`, `PII_ENCRYPTION`, `BLIND_INDEX`, or `service_role`.
- Verified all 14 documented frontend functional modules resolve cleanly in Next.js App Router (`29/29` routes built at Milestone 14; 37 on Next 16.5.0 as of 2026-12-13) with zero dead `"TODO"` handlers; backend endpoints not yet present in Part 1 at Milestone 14 were transparently documented (since 2026-12-13 the UI calls `/v1/me/tenants`, `/v1/dashboard/summary`, `/v1/accounts`, `/v1/traces`, `/v1/reports/ncrp` and `/v1/admin/tenants`; `/v1/notifications` and `/v1/search` still do not exist) and are listed in `docs/FRONTEND_API_MAPPING.md` and degrade gracefully with read-only context banners or lookup-by-ID inputs.
