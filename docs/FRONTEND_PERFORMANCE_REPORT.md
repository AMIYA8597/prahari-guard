# PRAHARI — Frontend Performance & Bundle Report (UI Milestone 13)

## 1. Build Bundle Analysis (`next build` — Next.js 15.5.29)

> **2026-12-13:** the app now builds on Next.js 16.5.0 (37 routes). The sizes below are from the 15.5.29 build and were not re-measured; Next 16 no longer prints per-route First Load JS in `next build` output.

From the clean production build after final Milestone 13 accessibility fixes:

- **Shared First Load JS by all routes:** `103 kB` (`chunks/1255` 46.3 kB + `chunks/4bd1b696` 54.2 kB + shared chunks 2.32 kB)
- **Middleware:** `95.3 kB`
- **Selected Key Route Bundle Sizes (First Load JS):**
  - `/` (Public Landing): `170 B` route / `106 kB` First Load JS
  - `/signin`: `6.29 kB` route / `225 kB` First Load JS
  - `/dashboard` (Command Centre): `11.9 kB` route / `228 kB` First Load JS (3D Three.js network scene is code-split via `next/dynamic(..., { ssr: false })` and excluded from initial critical render unless toggled)
  - `/dashboard/alerts`: `7.24 kB` route / `257 kB` First Load JS
  - `/dashboard/graph/[accountId]` (Cytoscape Graph Explorer): `5.31 kB` route / `222 kB` First Load JS
  - `/dashboard/holds/[holdId]`: `7.3 kB` route / `284 kB` First Load JS
  - `/dashboard/investigations/[caseId]`: `12.7 kB` route / `295 kB` First Load JS

## 2. Cold-Cache Runtime Web Vitals (Headless Chromium)

Measured using headless Chromium (`1440x900`) cold-context navigations against `next start -p 3101 -H 127.0.0.1` + live FastAPI E2E backend (`127.0.0.1:8010`), reading browser `PerformanceObserver` (`paint`, `largest-contentful-paint`, `layout-shift`) and Navigation/Resource Timing APIs:

| Route | TTFB (ms) | DCL (ms) | Load (ms) | FCP (ms) | LCP (ms) | CLS | Cold JS Transfer (KB) | Total Transfer (KB) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `/` | 5 | 49 | 392 | 220 | 220 | 0.0006 | 244.3 | 353.2 |
| `/signin` | 6 | 55 | 210 | 380 | 380 | 0.0037 | 244.3 | 352.5 |
| `/dashboard` | 8 | 67 | 301 | 508 | 508 | 0.0002 | 370.5 | 500.5 |
| `/dashboard/alerts` | 5 | 30 | 165 | 332 | 332 | 0.0002 | 370.5 | 500.5 |
| `/dashboard/graph/[accountId]` | 107 | 195 | 337 | 488 | 488 | 0.0002 | 376.0 | 510.6 |
| `/dashboard/investigations/[caseId]` | 18 | 43 | 202 | 360 | 360 | 0.0002 | 422.3 | 556.8 |

*(Note: Local loopback execution eliminates WAN RTT; production deployment latency will add geographic network RTT and TLS handshake.)*

## 3. Performance Engineering Practices Applied
- **Lazy 3D Scene:** `NetworkFlowScene.tsx` loads React Three Fiber/Three.js dynamically (`ssr: false`) behind an explicit user toggle so operational dashboard charts and alert tables are never blocked on WebGL initialization.
- **Bounded Graph Expansion:** `GraphExplorerWorkspace` caps node/edge expansions explicitly (`<= 2` hops per expansion click) and tracks zoom/node/edge budgets to keep Cytoscape layout frames fast.
- **Query Caching:** TanStack Query v5 handles stale-time deduplication (`staleTime` set per query, e.g. 60 s for dashboard summaries and 30 s for notifications) and invalidation only on mutated resource families.
- **Tree-Shaken Icons & Tables:** `next.config.ts` enables `optimizePackageImports` for `lucide-react` and `recharts`.
