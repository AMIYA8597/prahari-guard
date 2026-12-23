# PRAHARI — Frontend Test Report (UI Milestone 13)

## 1. Execution Summary

All static checks, unit/component tests, production build checks, and Playwright E2E browser journeys passed after the final code changes under `web/`.

| Check | Command (`cd web`) | Result | Scope |
| --- | --- | --- | --- |
| TypeScript | `npm run typecheck` (`tsc --noEmit`) | **PASS (0 errors)** | All `web/src/**`, `web/tests/**`, `web/e2e/**` |
| ESLint | `npm run lint` (`eslint . --max-warnings=0`) | **PASS (0 errors, 0 warnings)** | Next.js core-web-vitals + typescript-eslint |
| Unit & Component | `npm run test` (`vitest run`) | **PASS (8 files, 56 tests; re-run 2026-12-13 on Next 16.5.0)** | Formatters, RBAC, API client, contracts, shared components, safe redirects, BFF security, endpoint wiring |
| Production Build | `npm run build` (`next build`) | **PASS (37 routes incl. 3 API routes; re-run 2026-12-13 on Next 16.5.0)** | App Router routes |
| Playwright E2E + Axe | `npx playwright test` | **PASS (6/6, 26.5 s; re-run 2026-12-13 on Next 16.5.0)** | Journeys A–G + 6 viewports + WCAG 2.2 AA Axe |

## 2. Vitest Unit & Component Coverage (`web/tests/`)

1. **`tests/formatters-rbac.test.ts` (4 tests):**
   - Indian rupee formatting from integer paise (`formatInrFromPaise`, e.g., `12,34,567`) and `—` null handling.
   - IST (`Asia/Kolkata`) formatting from UTC timestamps.
   - `hasPermission` / `hasAnyPermission` client UX visibility helpers (non-authoritative UI gates).
   - Risk band and status normalization fallbacks.
2. **`tests/api-client.test.ts` (4 tests):**
   - Bearer + `Idempotency-Key` automatic injection on `POST`/`PATCH` calls.
   - Typed `PrahariApiError` parsing on RFC 7807 error payloads (`422 unknown_evidence`, `403 permission_denied`, `409 version_conflict`).
   - Empty `204 No Content` response handling.
   - Optional header omission when unauthenticated.
3. **`tests/components.test.tsx` (8 tests):**
   - `RiskBadge` accessible semantic label + colour rendering (including `UNAVAILABLE` grey fallback).
   - `StatusBadge` normalized labels across alert/case/hold/draft statuses.
   - `PermissionGate` conditional rendering + disabled fallback.
   - `ConfirmationDialog` mandatory confirmation text/reason enforcement.
   - `EvidenceReference`, `DataTable` sorting/empty states, `AuditTimeline`, and `ErrorState` retry button.
4. **`tests/contracts.test.ts` (4 tests):** Zod response schemas (health, dashboard, accounts, evidence, tenants, traces, AI drafts, reports) validated against OpenAPI-shaped payloads.
5. **`tests/safe-redirect.test.ts` (14 tests):** `sanitizeNextPath` keeps post-sign-in redirects to same-origin relative paths (open-redirect defence); `apiPath` path building.
6. **`tests/security.test.ts` (6 tests):** CSRF Origin/Referer checks, no `access_token` in session JSON, AI-artifact path traversal, cookie-mode proxy client, XSS escaping and strict CSP, per-request nonce CSP.
7. **`tests/endpoint-wiring.test.tsx` (13 tests):** KPI count formatting; dashboard cards use `/v1/dashboard/summary` totals and fall back to `N+` on failure; `TenantSwitcher` lists `/v1/me/tenants` and switches; STR/NCRP report lists; account directory cursor paging and `cases:read` gating; trace list status filter; institutions registry from `/v1/admin/tenants` with `admin:users` gating.
8. **`tests/more-components.test.tsx` (3 tests):**
   - `NotificationBell` unread filtering and navigation links.
   - `GraphExplorerWorkspace` accessible node/edge table alternative and selection drawer.
   - `InvestigatorPanel` evidence bundle citations and human draft review/approval controls.

## 3. Playwright End-to-End Browser Verification (`web/e2e/journeys.spec.ts`)

At UI Milestone 13, Playwright ran against a real **Next.js 15.5.29** production server (`http://127.0.0.1:3100`) and the **Part 1 FastAPI application** (`http://127.0.0.1:8010` via `web/e2e/support/run_e2e_backend.py`) backed by Part 1's deterministic in-memory repository adapters (with real HS256 JWT signing, `require(Permission.*)` enforcement, optimistic concurrency versioning, and cross-tenant isolation):

- **Journey A & B (`Analyst reviews alert, account mule profile, Cytoscape graph, and linked case`):**
  - Authenticated as `PRBA` analyst via `/signin` -> `/api/auth/session` HttpOnly cookie verification against `GET /v1/me`.
  - Filtered `/dashboard/alerts` by `CRITICAL`, opened alert detail, verified `Payer APP Scam Risk Assessment` & `Beneficiary Mule Risk Assessment` cards and reason codes.
  - Navigated to synthetic account profile, launched Cytoscape Graph Explorer (`/dashboard/graph/{accountId}`), switched to `Accessible Node & Edge Table`, and opened linked investigation case.
- **Journey C (`Fund Tracing review and recommendation acceptance`):**
  - Verified `/dashboard/fund-tracing/{traceId}` renders `Originating Seed Amount`, `Estimated Tainted Recoverable*`, and working JSON export button.
- **Journey D & E (`Restricted Analyst vs Nodal Officer Hold Approval & AI Draft Review`):**
  - Confirmed Analyst UI hides `Approve Hold` **and** direct `POST /v1/holds/{holdId}:approve` with Analyst JWT is rejected by the backend with **HTTP `403`**.
  - Signed in as `PRBA` Nodal Officer, approved Hold A via explicit confirmation modal (`Active (Awaiting Explanation)`), then reviewed & approved AI Draft A inside `AI Investigator` tab.
- **Journey F (`Cross-institution isolation`):**
  - Confirmed `PRBA` analyst attempting to open `PRBB` case or `PRBB` hold receives tenant-isolated not-found (`404` -> `"Case not found"`, `"Hold not found"`).
- **Responsive & Accessibility Suite:**
  - Verified zero horizontal overflow across `360px`, `390px`, `768px`, `1024px`, `1440px`, and `1920px`.
  - Passed `@axe-core/playwright` (`wcag2a`, `wcag2aa`, `wcag21a`, `wcag21aa`, `wcag22aa`) with 0 critical/serious violations across `/dashboard`, `/dashboard/alerts`, `/dashboard/models`, and `/dashboard/admin/audit`.

## 4. Test Environment Limitations
- Local Docker Desktop (`com.docker.service`) was stopped without host elevation during this phase (documented in `KNOWN_LIMITATIONS.md`), so E2E Playwright exercised FastAPI with deterministic Part 1 in-memory repositories rather than live Supabase Postgres + Redis containers. Live Postgres RLS + Supabase Auth E2E smoke should be run once Docker Desktop or staging Supabase is attached.
