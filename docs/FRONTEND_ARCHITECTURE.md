# PRAHARI — Frontend Architecture (Layer 3)

> **UI Milestone 0 Deliverable** | Grounded in Part 1 (`backend/`, `docs/openapi.json`, `docs/layer-contracts.md`) and Part 2 (`ai/`).

---

## 1. Repository Location Note

Per the repository's canonical `AGENTS.md` layout and pre-existing `web/README.md`, the Layer 3 Next.js application resides at `web/` (rather than `apps/web/`). All references to `apps/web/` in the master build prompt map 1:1 to `web/` in `d:\work\prahari-Guard\web\`.

---

## 2. High-Level System Architecture

```
                         PRAHARI WEB CONSOLE (web/)
                                     |
                                     v
                     Next.js App Router (Server-First)
                                     |
        +----------------------------+----------------------------+
        |                            |                            |
        v                            v                            v
  Public & Auth                 Protected Shell              Route Error /
 (/, /signin, /signup,     (/dashboard/*, RBAC &          Loading Boundaries
  /invitation, /mfa)        Tenant Header Context)
        |                            |
        v                            v
  Supabase Auth              Application Modules
 (@supabase/ssr)       (Dashboard, Alerts, Payments,
  Session Cookies      Accounts, Graph, Investigations,
                       Fund Tracing, Holds, Consortium,
                       Models, Reports, Admin, Settings)
                                     |
        +----------------------------+----------------------------+
        |                            |                            |
        v                            v                            v
  Typed API Client          TanStack Query Layer        Feature Flags &
 (web/src/lib/api/)         (Server-paginated keys,     Permission Gates
  JWT + X-Prahari-Tenant     safe invalidation)         (UX visibility only;
  Idempotency-Key                                        backend enforces)
        |
        v
  Part 1 FastAPI Backend (/v1/*)
  - RFC 9457 application/problem+json
  - Tenant RLS via tenant_tx(tenant_id)
  - Maker-checker holds, policies, STR/NCRP
  - Evidence bundles & grounded draft validation
  - Part 2 AI artifacts & LangGraph investigator bridge
```

---

## 3. Rendering & Code-Splitting Strategy

1. **Server Components by Default:** Layouts, route shells, static regulatory disclaimers, and Part 2 offline artifact summaries (`ai/artifacts/reports/*.json`, `ai/artifacts/manifests/*.json`) load on the server without shipping unnecessary JS to the client.
2. **Isolated Client Boundaries:** Only interactive tables (`@tanstack/react-table`), forms (`react-hook-form` + `zod`), charts (`recharts`), graph explorer (`cytoscape`), optional 3D scene (`@react-three/fiber` + `@react-three/drei`), and confirmation dialogs are Client Components.
3. **Dynamic Imports for Heavy Bundles:**
   - Cytoscape graph explorer (`web/src/components/graph/GraphExplorerWorkspace.tsx`) — `next/dynamic` import on `/dashboard/graph/[accountId]`.
   - Optional 3D network visualization (`web/src/components/3d/NetworkFlowScene.tsx`) — disabled on mobile (`< 1024px`) and under `prefers-reduced-motion: reduce`; dynamically imported only when explicitly enabled.
   - Recharts chart panels (`web/src/components/charts/DashboardCharts.tsx`) — dynamically imported on `/dashboard`.
   - There is no in-app PDF previewer; reports are downloaded from the API.

---

## 4. Central Typed API Client (`web/src/lib/api/`)

All FastAPI requests flow exclusively through a single typed client generated against `docs/openapi.json` (`openapi-typescript`):

- **Auth & Tenant Scoping:** Attaches `Authorization: Bearer <access_token>` from Supabase session (or authenticated server/test session) and `X-Prahari-Tenant: <tenant_code>` when operating in multi-tenant context.
- **Idempotency:** Automatically generates/accepts `Idempotency-Key` headers for mutating `POST`/`PUT` endpoints wrapped by Part 1 `run_idempotent()`.
- **Correlation:** Attaches `X-Request-Id` and surfaces backend `X-Request-Id` + `Server-Timing` telemetry on errors and scoring diagnostics.
- **Error Normalization (RFC 9457):** Parses `application/problem+json` (`type`, `title`, `status`, `detail`, `instance`, `errors[]`) into typed `ApiProblemError`:
  - `401` (`unauthenticated`): clears stale session state and redirects to `/signin?reason=session_expired&next=...`.
  - `403` (`forbidden`): displays explicit permission/tenant denial state without exposing hidden capabilities.
  - `404` (`not_found`): respects Part 1 cross-tenant isolation (`404` for another tenant's resource).
  - `409` (`conflict`, `invalid_state_transition`, `idempotency_conflict`): surfaces optimistic-lock version mismatch or maker-checker conflict and prompts refresh.
  - `422` (`validation_error`, `sop_violation`, `unknown_evidence`, `policy_invalid`): maps field/claim errors cleanly into form & draft validation UI.
  - `429` (`rate_limited`): parses `Retry-After` and pauses retries safely.
  - `5xx` / timeout / abort: cancels via `AbortSignal`, retries only idempotent `GET` requests up to bounded limit, never fabricates fallback data.

---

## 5. Security & Authority Boundaries

- **Zero Secrets in Browser:** `SUPABASE_SERVICE_ROLE_KEY`, database credentials, `PII_ENCRYPTION_KEYS`, `BLIND_INDEX_KEY`, `CONSORTIUM_HMAC_KEYS`, `API_KEY_PEPPER`, and LLM keys are never referenced in `web/src/` client bundles (`NEXT_PUBLIC_*` restricted strictly to `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY`, `NEXT_PUBLIC_API_BASE_URL`, and `NEXT_PUBLIC_FF_*` feature flags).
- **Per-request nonce CSP:** `src/proxy.ts` sets the Content-Security-Policy on every response (redirects included) from `src/lib/security/csp.ts`: `script-src 'self' 'nonce-<random>' 'strict-dynamic'`, with no `'unsafe-inline'` for scripts (`'unsafe-eval'` is added only in development for React refresh). The root layout reads the request headers, so every route renders dynamically and Next.js stamps the nonce on its own scripts. Open item: Supabase-mode sign-in still keeps the session in browser storage; moving it to httpOnly cookies (server-side Supabase auth, like the JWT-paste BFF) is tracked as a follow-up.
- **Backend Is Sole Authority:** `PermissionGate` hides controls a user cannot perform for cleaner UX, while FastAPI `require(Permission.*)` + Postgres RLS remain the sole enforcement authority.
- **Synthetic & Draft Disclosures:** All banking entities (`PRBA`, `PRBB`, `PRBC`), customer records, RBI Draft SOP timers (`rbi_draft_2026_09_11.yaml`), and AI drafts (`[DRAFT — NON-BINDING]`, `requires_human_review = true`) remain clearly labelled throughout the UI.
