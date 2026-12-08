# PART 6 — Milestone 3: Frontend Dependency Security Report

- **Date**: 2026-12-06 (IST)
- **Target**: `web/` (`@prahari/web`)
- **Production Audit Status (`npm audit --omit=dev`)**: **PASS — 0 vulnerabilities** (down from 3: 1 moderate, 2 high)
- **Full Dev+Prod Audit Status (`npm audit`)**: **3 dev-only vulnerabilities** (1 moderate, 2 critical in `vitest` test runner)

---

## 1. Baseline Advisories Audited & Remediated (`npm audit --omit=dev`)

| Package | Baseline Version | Dependency Path | Advisories (GHSA) | Baseline Exposure in PRAHARI | Resolution Applied | Post-Fix `npm audit --omit=dev` |
| --- | --- | --- | --- | --- | --- | --- |
| `postcss` | `8.4.31` | `next@15.5.29` -> `node_modules/next/node_modules/postcss` (transitive bundled) | `GHSA-qx2v-qp2m-jg93` (Mod, CVSS 6.1), `GHSA-6g55-p6wh-862q` (High, CVSS 7.5), `GHSA-fxqj-rqcc-2cmp` (Mod), `GHSA-r28c-9q8g-f849` (High, CVSS 7.5) | **Build-time only** on static developer CSS (`globals.css`); no runtime CSS parsing of user input | Upgraded `next` to `^16.5.0` (bundled PostCSS updated; `@tailwindcss/postcss@4.3.5` already used `postcss@8.5.34`) | **0 vulnerabilities (Resolved)** |
| `next` | `15.5.29` | Direct (`web/package.json`) | Wrapper advisory for bundled `postcss <=8.5.22` | Same as above; no Next.js 15.x patch existed without `postcss <=8.5.22` | Upgraded `next` and `eslint-config-next` to `^16.5.0`; updated `eslint.config.mjs` to native ESLint 9 flat config; migrated `middleware.ts` -> `proxy.ts`; resolved 7 React 19 compiler lint checks | **0 vulnerabilities (Resolved)** |
| `zod` | `3.25.76` | Direct (`web/package.json`) + `@hookform/resolvers@5.9.2` | `GHSA-mrhx-c7xc-m3w5` (High, CVSS 7.5: memory exhaustion on oversized constrained collections) | **Bounded** (schemas validate bounded API DTOs and form fields; BFF `/api/auth/session` bounds `access_token <= 8192` chars and backend enforces `MAX_BODY_BYTES`) | Upgraded `zod` to `^4.6.7`; updated `z.record(z.unknown())` -> `z.record(z.string(), z.unknown())` in `contracts.ts`, `z.ZodType<T>` in `client.ts`, and `useForm<z.input<...>, unknown, z.output<...>>` in `fund-tracing` & `holds` | **0 vulnerabilities (Resolved)** |

---

## 2. Residual Dev-Only Advisories (`npm audit`)

| Package | Installed Version | Path | Advisories (GHSA) | Runtime Exposure | Disposition |
| --- | --- | --- | --- | --- | --- |
| `tinypool` / `@vitest/mocker` | `vitest@3.2.7` | Direct devDependency (`vitest: ^3.1.4`) | `GHSA-5gmw-xhrv-c9v3` (Crit), `GHSA-85c8-ppgw-ccpr` (Crit), `GHSA-82fw-gwwq-j7x9` (Mod), `GHSA-qxg6-89mg-rqv8` (Mod) | **Zero production runtime exposure** (Vitest unit test runner only, never imported by Next.js app/BFF). Note: `web/Dockerfile` currently copies `node_modules` without `npm prune --omit=dev`. | **Accepted dev-only residual risk** for synthetic research demo; recommend pruning devDependencies in `web/Dockerfile` before any container promotion. |
