# PART 6 — Milestone 3: Dependency Remediation Log

- **Date**: 2026-12-06 (IST)
- **Scope**: `web/package.json`, `web/package-lock.json`, and compatibility updates in `web/`

---

## 1. Staged Remediation Steps & Verification

### Stage 1 — `zod` (`^3.25.32` / `3.25.76` -> `^4.6.7`)
- **Pre-Check**: Verified `@hookform/resolvers@5.9.2` peerDependencies explicitly support `zod: '^3.25.0 || ^4.0.0'`.
- **Action**: `npm install zod@4.6.7` in `web/`.
- **Breaking Changes Addressed**:
  1. `web/src/types/api/contracts.ts`: Updated 15 occurrences of `z.record(z.unknown())` to `z.record(z.string(), z.unknown())`.
  2. `web/src/lib/api/client.ts`: Updated `schema?: z.ZodType<T, z.ZodTypeDef, unknown>` to `schema?: z.ZodType<T>`.
  3. `web/src/app/(protected)/dashboard/fund-tracing/page.tsx` & `web/src/app/(protected)/dashboard/holds/page.tsx`: Updated `useForm` generic signature to `useForm<z.input<typeof Schema>, unknown, z.output<typeof Schema>>` for `z.coerce.number()` input inference.
- **Verification**: `npm run check` (`tsc`: 0 errors, `eslint`: 0 warnings, `vitest`: 28/28 passed) + `npm run build` (`29/29` static pages) passed.

### Stage 2 — `next` & `eslint-config-next` (`^15.3.3` / `15.5.29` -> `^16.5.0`)
- **Pre-Check**: Verified `next@16.5.0` peerDependencies match installed `react@19.1.0`, `react-dom@19.1.0`, `@playwright/test@1.52.0`, `eslint@9.27+`, `typescript@5.8.3`.
- **Action**: `npm install next@16.5.0 eslint-config-next@16.5.0` in `web/`.
- **Breaking Changes Addressed**:
  1. `web/eslint.config.mjs`: Switched from `FlatCompat` to native ESLint 9 flat config imports (`eslint-config-next/core-web-vitals`, `eslint-config-next/typescript`).
  2. `web/src/middleware.ts` -> `web/src/proxy.ts`: Migrated deprecated `middleware` convention to Next.js 16 `proxy` export (`export async function proxy(request: NextRequest)`), preserving `/dashboard/:path*` auth guard.
  3. React 19 ESLint compiler rules (`eslint-plugin-react-hooks` v7):
     - `fund-tracing/page.tsx`, `payments/page.tsx`: Replaced `Date.now()` in render defaults with pure React `useId()`.
     - `dashboard/page.tsx`: Replaced `Date.now()` inside `useMemo` with `alertsQ.dataUpdatedAt`.
     - `invitation/page.tsx`: Derived initial invalid-param state and deferred fallback state update via `queueMicrotask`.
     - `GraphExplorerWorkspace.tsx`: Replaced `useEffect` prop-sync with render-time prop comparison (`prevInitial !== initialData`) and deferred `setCanvasUnavailable` via `queueMicrotask`.
     - `auth-context.tsx`: Deferred `hydrate()` invocation via `setTimeout(..., 0)` with cleanup.
     - `DataTable.tsx`: Documented `// eslint-disable-next-line react-hooks/incompatible-library` for TanStack Table v8 `useReactTable()`.
- **Verification**:
  - `npm run check`: **PASS** (`tsc --noEmit`: 0 errors; `eslint . --max-warnings=0`: 0 warnings; `vitest run`: 6 files, 28/28 tests passed).
  - `npm run build`: **PASS** (`Next.js 16.5.0 (Turbopack)`, 28/28 static pages + 9 dynamic routes = 37 routes, `Proxy (Middleware)` enabled cleanly).
  - `npm audit --omit=dev`: **PASS** (`found 0 vulnerabilities`).
  - `npm run test:e2e`: **PASS** (6/6 Chromium Playwright journeys + Axe WCAG 2.2 AA passed in `29.2s`, confirming SSR, BFF `httpOnly` cookie session, `/api/proxy/[...path]`, Cytoscape, and `proxy.ts` redirect/auth flows work identically on Next 16.5.0).
