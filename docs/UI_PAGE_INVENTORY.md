# PRAHARI — UI Page Inventory

> **UI Milestone 0 Deliverable** | Complete route map for `web/src/app/`.

| Route | Auth Scope | Primary Users | Backend / Artifact Sources | Status Target |
| --- | --- | --- | --- | --- |
| `/` | Public | Evaluators, Operators | Static product landing + Sign-in CTA (zero fake metrics) | M2 |
| `/signin` | Public | All users | Supabase Auth (`signInWithPassword`) + dev JWT test flow | M2 |
| `/signup` | Public | Invited users | Supabase Auth signup / invitation acceptance | M2 |
| `/invitation` | Public | Invited users | Supabase token verification + redirect | M2 |
| `/mfa` | Public / Partial | MFA-enrolled users | Supabase Auth MFA challenge (`mfa.verify`) | M2 |
| `/dashboard` | Protected | All roles | Bounded `/v1/alerts`, `/v1/cases`, `/v1/payments`, `/v1/holds`, `/v1/reports/sop-mis`, `/v1/reports/sop-breaches`, `/health/ready`, optional 3D summary scene | M3 |
| `/dashboard/alerts` | `alerts:read` | Analyst, Nodal, Compliance, Admin, Auditor | `GET /v1/alerts`, `POST /v1/alerts/{id}:dismiss` | M4 |
| `/dashboard/alerts/[alertId]` | `alerts:read` | Analyst, Nodal, Compliance, Admin, Auditor | `/v1/alerts`, `/v1/payments/{id}`, `/v1/accounts/{id}/mule-profile`, `/v1/cases/{id}` | M4 |
| `/dashboard/payments` | `payments:read` | Analyst, Nodal, Compliance, Admin, Auditor | `GET /v1/payments` | M4 |
| `/dashboard/payments/[paymentId]` | `payments:read` | Analyst, Nodal, Compliance, Admin, Auditor | `GET /v1/payments/{decision_id}`, `POST .../review`, `POST /v1/payments/score` simulator | M4 |
| `/dashboard/accounts` | `cases:read` | Analyst, Nodal, Compliance, Admin, Auditor | Account UUID lookup + links from Alerts/Cases/Holds | M5 |
| `/dashboard/accounts/[accountId]` | `cases:read` | Analyst, Nodal, Compliance, Admin, Auditor | `GET /v1/accounts/{id}/mule-profile`, `/v1/graph/accounts/{id}/neighbourhood` summary | M5 |
| `/dashboard/graph` | `graph:read` | Analyst, Nodal, Compliance, Admin, Auditor | Account lookup -> `/dashboard/graph/[accountId]` | M6 |
| `/dashboard/graph/[accountId]` | `graph:read` | Analyst, Nodal, Compliance, Admin, Auditor | `GET /v1/graph/accounts/{id}/neighbourhood` (Cytoscape + accessible list view) | M6 |
| `/dashboard/investigations` | `cases:read` | Analyst, Nodal, Compliance, Admin, Auditor | `GET /v1/cases` | M7 |
| `/dashboard/investigations/[caseId]` | `cases:read` | Analyst, Nodal, Compliance, Admin, Auditor | `GET /v1/cases/{id}`, `:assign`, `/notes`, `:close`, `/evidence-bundle`, `InvestigatorPanel` | M7 / M10 |
| `/dashboard/fund-tracing` | `traces:read` | Analyst, Nodal, Compliance, Admin, Auditor | `POST /v1/complaints` trace initiation + trace ID lookup | M8 |
| `/dashboard/fund-tracing/[traceId]` | `traces:read` | Analyst, Nodal, Compliance, Admin, Auditor | `GET /v1/traces/{id}`, `/recommendations`, `:accept`, `:reject` | M8 |
| `/dashboard/holds` | `holds:read` | Analyst, Nodal, Compliance, Admin, Auditor | `GET /v1/holds`, `POST /v1/holds` | M9 |
| `/dashboard/holds/[holdId]` | `holds:read` | Analyst, Nodal, Compliance, Admin, Auditor | `GET /v1/holds/{id}`, `/timeline`, `:approve`, `:second-approve`, `:reject`, `/explanations`, `:decide`, `/lea-instructions` | M9 |
| `/dashboard/consortium` | `consortium:operate` or `consortium:lookup` | Consortium Operator, Platform Admin | `GET /v1/consortium/clusters`, `POST /v1/consortium/lookup`, Part 2 synthetic benchmarks | M11 |
| `/dashboard/consortium/networks` | `consortium:operate` | Consortium Operator, Platform Admin | `GET /v1/consortium/clusters/{cluster_id}` network view | M11 |
| `/dashboard/models` | `admin:models` (or permitted view) | Bank Admin, Platform Admin | `GET /v1/admin/models`, Part 2 manifests & `full_evaluation_summary.json` & drift report | M11 |
| `/dashboard/models/[modelId]` | `admin:models` | Bank Admin, Platform Admin | Model detail, calibration, drift, `POST /v1/admin/models/{id}:promote` | M11 |
| `/dashboard/reports` | `reports:read` / `reports:export_*` | Nodal, Compliance, Bank Admin, Auditor | `GET /v1/reports/sop-mis`, `/sop-breaches`, STR/NCRP create/approve/export | M11 |
| `/dashboard/reports/[reportId]` | `reports:export_str` / `ncrp` | Compliance Officer | `GET /v1/reports/str/{id}/export` or `/ncrp/{id}/export` (`?kind=str\|ncrp`) | M11 |
| `/dashboard/notifications` | Protected | All authenticated users | Actionable queue alerts, holds, SOP breaches | M2 / M9 |
| `/dashboard/settings` | Protected | All authenticated users | Profile, MFA enrollment, theme, reduced-motion & density preferences | M12 |
| `/dashboard/admin/users` | `admin:users` / `admin:api_clients` | Bank Admin, Platform Admin | `GET/POST /v1/admin/memberships`, `/v1/admin/api-clients` | M12 |
| `/dashboard/admin/institutions` | `admin:tenants` or authenticated view | Platform Admin / Bank Admin | Active tenant context + synthetic institution reference | M12 |
| `/dashboard/admin/policies` | `admin:policies` | Bank Admin, Platform Admin | `GET/POST/PUT /v1/admin/policies`, `:simulate`, `:approve`, `:activate`, `:shadow` | M12 |
| `/dashboard/admin/models` | `admin:models` | Bank Admin, Platform Admin | Model registration (`POST /v1/admin/models`) & promotion | M12 |
| `/dashboard/admin/audit` | `audit:read` | Compliance, Bank Admin, Auditor, Platform Admin | `GET /v1/audit`, `POST /v1/audit:verify` | M12 |
