# PRAHARI — UI Implementation Status (Layer 3)

- **Current Milestone:** UI Milestone 14 — Final Audit & Part 4 Security Handoff (**COMPLETE — All UI M0–M14 Complete**)
- **Frontend Root:** `web/`
- **Next Phase:** Part 4 — Adversarial Security Review, Live Postgres RLS Verification & Production Hardening

## Milestone Checklist

- [x] **UI M0:** Repository inspection, Part 1 OpenAPI (`docs/openapi.json`) & Part 2 AI contract mapping, deliverables authored (`FRONTEND_ARCHITECTURE.md`, `FRONTEND_API_MAPPING.md`, `UI_PAGE_INVENTORY.md`, `UI_PERMISSION_MATRIX.md`, `UI_IMPLEMENTATION_STATUS.md`).
- [x] **UI M1:** Next.js App Router, TypeScript, Tailwind CSS, shadcn/ui primitives, Zod, React Hook Form, TanStack Query, Supabase SSR/browser clients, typed OpenAPI client, `DESIGN_SYSTEM.md`.
- [x] **UI M2:** Authentication (`/signin`, `/signup`, `/invitation`, `/mfa`), protected layout, desktop/mobile application shell, institution context, notification bell.
- [x] **UI M3:** Operational Dashboard command centre + optional lazy-loaded 3D network scene.
- [x] **UI M4:** Alerts list & detail + Payments list, detail & simulated APP scam warning workbench.
- [x] **UI M5:** Account Intelligence & mule risk explanation views.
- [x] **UI M6:** Cytoscape.js Graph Explorer + bounded expansion + accessible node/edge list alternative.
- [x] **UI M7:** Investigation & Case Management workspace (tabs, notes, timeline, actions).
- [x] **UI M8:** Fund Tracing (Golden-Hour complaint trace initiation, directed flow visualization, recommendations, export).
- [x] **UI M9:** Hold Management & RBI Draft SOP approval/deadline workspace.
- [x] **UI M10:** AI Investigator Panel (evidence-grounded drafts, citations, human review, feature flags, failure states).
- [x] **UI M11:** Consortium Intelligence, Model Intelligence & Drift Monitoring, Reports & Exports.
- [x] **UI M12:** Administration (Users, Institutions, Policies, Models, Audit viewer) & Settings.
- [x] **UI M13:** Responsive (360–1920px), WCAG 2.2 AA / axe-core, Vitest + Testing Library, Playwright E2E Journeys A–F, Web Vitals & bundle performance audit.
- [x] **UI M14:** Final UI integration review, dead-control/secret-bundle audit, security assumptions handoff (`UI_SECURITY_ASSUMPTIONS.md`).

## Recorded Backend Dependencies (Part 1)

1. `GET /v1/me/tenants` (multi-tenant switcher discovery).
2. `GET /v1/dashboard/summary` (aggregated counts without multi-page traversal).
3. `GET /v1/accounts` (account directory search/list).
4. `GET /v1/alerts/{id}` & `POST /v1/cases` (direct alert fetch & manual case creation).
5. `GET /v1/traces` (list traces).
6. `GET /v1/investigator/cases/{id}/drafts` & live LangGraph HTTP bridge.
7. `GET /v1/reports/str` & `GET /v1/reports/ncrp` (report listings).
8. `GET /v1/notifications` & `GET /v1/search` & `GET /v1/admin/tenants`.
