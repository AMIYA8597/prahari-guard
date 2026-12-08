# PRAHARI — Frontend Test Report (UI Milestone 13)

## 1. Execution Summary

All static checks, unit/component tests, production build checks, and Playwright E2E browser journeys passed after the final code changes under `web/`.

| Check | Command (`cd web`) | Result | Scope |
| --- | --- | --- | --- |
| TypeScript | `npm run typecheck` (`tsc --noEmit`) | **PASS (0 errors)** | All `web/src/**`, `web/tests/**`, `web/e2e/**` |
| ESLint | `npm run lint` (`eslint . --max-warnings=0`) | **PASS (0 errors, 0 warnings)** | Next.js core-web-vitals + typescript-eslint |
| Unit & Component | `npm run test` (`vitest run`) | **PASS (4 files, 19 tests)** | Formatters, RBAC, API client, shared components |
| Production Build | `npm run build` (`next build`) | **PASS (29 routes compiled)** | App Router static + dynamic routes |
| Playwright E2E + Axe | `npx playwright test` | **PASS (5/5 suites, 25.1s)** | Journeys A–F + 6 viewports + WCAG 2.2 AA Axe |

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
4. **`tests/more-components.test.tsx` (3 tests):**
   - `NotificationBell` unread filtering and navigation links.
   - `GraphExplorerWorkspace` accessible node/edge table alternative and selection drawer.
   - `InvestigatorPanel` evidence bundle citations and human draft review/approval controls.

## 3. Playwright End-to-End Browser Verification (`web/e2e/journeys.spec.ts`)

Playwright ran against a real **Next.js 15.5.29** production server (`http://127.0.0.1:3100`) and the **Part 1 FastAPI application** (`http://127.0.0.1:8010` via `web/e2e/support/run_e2e_backend.py`) backed by Part 1's deterministic in-memory repository adapters (with real HS256 JWT signing, `require(Permission.*)` enforcement, optimistic concurrency versioning, and cross-tenant isolation):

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
