# PRAHARI — Layer 3: Web Console

Next.js 16 / React 19 analyst and nodal-officer console for the Layer 1 API. All data is synthetic
(see `SECURITY.md` for the simulation boundary).

## Architecture

- **BFF session proxy:** the browser never holds a Supabase JWT. `src/app/api/auth/session` sets an
  `HttpOnly` session cookie and `src/app/api/proxy/[...path]` forwards calls to the API with CSRF
  Origin checks. See `docs/FRONTEND_ARCHITECTURE.md` and `docs/UI_SECURITY_ASSUMPTIONS.md`.
- **Typed API client:** generated from `docs/openapi.json` (`npm run gen:api`), validated with Zod 4
  and cached with TanStack Query.
- **Route groups:** `src/app/(public)` (sign-in) and `src/app/(protected)` (console pages). Page
  inventory and permissions: `docs/UI_PAGE_INVENTORY.md`, `docs/UI_PERMISSION_MATRIX.md`.
- **Trace graph:** Cytoscape over `/v1/graph/...`.

## Commands (PowerShell, from `web/`)

```powershell
npm ci
```

```powershell
npm run dev
```

```powershell
npm run check
```

```powershell
npm run build
```

```powershell
npm run test:e2e
```

- `check` = `tsc --noEmit`, ESLint (`--max-warnings=0`) and Vitest (`tests/`).
- `test:e2e` runs the Playwright journeys in `e2e/` against a running stack.
- `gen:api` regenerates `src/types/api/openapi.d.ts` after the backend OpenAPI changes.

Test results and audit status: `docs/FRONTEND_TEST_REPORT.md`, `docs/SECURITY_IMPLEMENTATION_STATUS.md`.
Integration contracts with Layer 1: `docs/layer-contracts.md` (Section S16).
