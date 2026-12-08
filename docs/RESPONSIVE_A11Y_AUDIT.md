# PRAHARI — Responsive & Accessibility Audit (UI Milestone 13)

## 1. Scope & Standards
- **Standard Targeted:** WCAG 2.2 Level AA (`wcag2a`, `wcag2aa`, `wcag21a`, `wcag21aa`, `wcag22aa`).
- **Automated Engine:** `@axe-core/playwright` (Axe 4.14 ruleset) executed against a live Next.js production server (`next start -H 127.0.0.1 -p 3100`) connected to the Part 1 FastAPI backend (`web/e2e/support/run_e2e_backend.py`).
- **Viewport Matrix Verified in Headless Chromium:**
  - `360 x 800` (small mobile)
  - `390 x 844` (standard mobile)
  - `768 x 1024` (tablet portrait)
  - `1024 x 768` (small laptop / tablet landscape)
  - `1440 x 900` (analyst desktop)
  - `1920 x 1080` (operations monitor)

## 2. Responsive Layout Findings
- **Horizontal Overflow Check:** Passed on all 6 viewports (`360px` to `1920px`) on `/dashboard` (`document.documentElement.scrollWidth <= window.innerWidth + 2`).
- **Mobile Navigation & Tables:** `AppSidebar` collapses to a drawer below `lg` (`1024px`); `DataTable` supports `renderMobileCard` card views below `md` (`768px`) alongside horizontally scrollable desktop tables (`overflow-x-auto`).
- **Semantic Risk Indicators:** Risk signals consistently combine semantic colour styling with explicit readable text labels (`LOW`, `GUARDED`, `MEDIUM`, `HIGH`, `CRITICAL`, `UNAVAILABLE`) across `RiskBadge`, `ScoreIndicator`, and charts so status is never conveyed by colour alone.

## 3. WCAG 2.2 AA Audit & Remediations Applied

All critical and serious violations detected by `axe-core` were resolved and re-verified to **0 serious/critical violations** across `/dashboard`, `/dashboard/alerts`, `/dashboard/models`, and `/dashboard/admin/audit`:

1. **`color-contrast` (SC 1.4.3):**
   - Darkened `--brand-cyan` from `#0284c7` to `#0369a1` in `web/src/app/globals.css` so inline links and badges exceed `4.5:1` contrast on `#ffffff` and `#f8fafc`.
   - Updated `<kbd>` shortcut indicator in `web/src/components/layout/AppHeader.tsx` to `text-[var(--ink-secondary)]`.
   - Darkened `--ink-muted` in `web/src/app/globals.css` from `#64748b` to `#475569` so subtle slate table headers (`bg-[var(--bg-subtle)]` `#f1f5f9`) exceed `4.5:1` contrast.
2. **`label-content-name-mismatch` (SC 2.5.3):**
   - Prefixed the Institution Switcher button in `AppHeader.tsx` with `<span className="sr-only">Switch institution </span>` so the visible bank name/code matches the accessible name.
3. **`aria-prohibited-attr` (SC 4.1.2):**
   - Added `role="status"` on `LoadingSkeleton` in `web/src/components/shared/LoadingSkeleton.tsx` when `aria-label` is supplied.
4. **`target-size` (`wcag258`, SC 2.5.8):**
   - Enlarged compact Alert Ref and Account/Payment links inside `web/src/app/(protected)/dashboard/alerts/page.tsx` (`inline-flex min-h-6 items-center` with `gap-1` vertical separation) so clickable targets meet `>= 24px` height/spacing.
5. **`svg-img-alt` & `aria-hidden-focus` (SC 1.1.1, SC 4.1.2):**
   - Updated `DistributionBarChart` and `DistributionPieChart` in `web/src/components/charts/DashboardCharts.tsx` with explicit descriptive `aria-label` strings on `role="img"` wrappers, `accessibilityLayer={false}` on charts, `rootTabIndex={-1}` on Recharts `<Pie>`, and `aria-hidden="true"` around internal SVG primitives.
6. **Non-Visual Graph Access & Reduced Motion:**
   - `GraphExplorerWorkspace` exposes an accessible tabular tab (`Accessible Node & Edge Table`) mirroring all loaded Cytoscape nodes and edges with keyboard selection buttons.
   - `prefers-reduced-motion` is respected in CSS and `usePrefersReducedMotion()` (`web/src/lib/utils/reduced-motion.ts`).

## 4. Residual Accessibility Caveats
- Automated `axe-core` audit in E2E covers 4 representative authenticated operational routes (`/dashboard`, `/dashboard/alerts`, `/dashboard/models`, `/dashboard/admin/audit`); additional secondary detail routes and dark-mode contrast should be audited with a screen reader (NVDA/VoiceOver) and keyboard-only sweep before external bank UAT.
- PDF rendering uses browser-accessible structured export previews and JSON audit bundles; when `react-pdf` binary previews are enabled in later deployment, PDF/UA tagging must be validated separately.
