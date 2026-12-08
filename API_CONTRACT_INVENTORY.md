# PRAHARI — API Contract Inventory (Milestone 2 Reconciled)

**OpenAPI Source**: `docs/openapi.json` (exported via `uv run poe openapi`)
**Milestone 2 Reconciled Totals**: **89 paths**, **99 HTTP operations**, **177 component schemas**.
**Frontend Generated Types**: `web/src/types/api/openapi.d.ts` (`npm run gen:api`) & Zod validators `web/src/types/api/contracts.ts`.

---

## 1. Reconciled Endpoints Added / Harmonized in Milestone 2

| Endpoint / Schema | Method | Permission / Auth | Purpose & Contract Notes | Status |
| --- | --- | --- | --- | --- |
| `/v1/alerts/{alert_id}` | `GET` | `alerts:read` | Single-record tenant-scoped alert lookup (`404` cross-tenant) | **Implemented & Tested** |
| `/v1/cases` | `POST` | `cases:write` + Idempotency | Manual case creation & alert-to-case promotion (`409` if already linked/dismissed) | **Implemented & Tested** |
| `/v1/accounts` | `GET` | `cases:read` | Pseudonymous tenant account directory with keyset cursor & optional `mule_score` | **Implemented & Tested** |
| `/v1/dashboard/summary` | `GET` | `CurrentPrincipal` | Server-side bounded role-filtered KPI counts + explicit `mode: "simulated"` | **Implemented & Tested** |
| `/v1/traces` | `GET` | `traces:read` | List tenant golden-hour fund traces with `status` filter | **Implemented & Tested** |
| `/v1/investigator/cases/{case_id}/drafts` | `GET` | `investigator:read_evidence` | Retrieve persisted AI investigation drafts for `case_id` (`404` cross-tenant) | **Implemented & Tested** |
| `/v1/investigator/cases/{case_id}/drafts:generate` | `POST` | `investigator:write_draft` + Idempotency | Server-side grounded synthesis via Part 2 LangGraph (`GroundedInvestigatorAgent`) with prompt-injection stripping, deterministic fallback, and `EV:` validation | **Implemented & Tested** |
| `/v1/reports/str` | `GET` | `reports:read` | Tenant-scoped list of `[DRAFT — NON-BINDING]` STR reports | **Implemented & Tested** |
| `/v1/reports/ncrp` | `GET` | `reports:read` | Tenant-scoped list of simulated NCRP reports | **Implemented & Tested** |
| `/v1/me/tenants` | `GET` | `CurrentPrincipal` | Returns authenticated principal's accessible tenants & roles | **Implemented & Tested** |
| `/v1/admin/tenants` | `GET` | `admin:users` (`admin:tenants` for all) | Returns platform tenant directory (`PLATFORM_ADMIN`) or own tenant (`BANK_ADMIN`) | **Implemented & Tested** |
| `/health/ready` (`HealthReadySchema`) | `GET` | Public | Accepts `{status: "ready", components: {db, redis}}` cleanly in frontend contract | **Reconciled & Tested** |

---

## 2. Full Domain Route Coverage (89 Paths / 99 Operations)

- **Health & Observability**: `/health/live`, `/health/ready`, `/version`, `/metrics`
- **Identity & Admin**: `/v1/me`, `/v1/me/tenants`, `/v1/auth/logout`, `/v1/admin/tenants`, `/v1/admin/memberships`, `/v1/admin/users/{user_id}:revoke-sessions`, `/v1/admin/api-clients`, `/v1/admin/api-clients/{client_id}:revoke`, `/v1/admin/policies*`, `/v1/admin/models*`, `/v1/admin/risk-feeds*`
- **Ingest & Customers**: `/v1/customers/*`, `/v1/accounts*`, `/v1/liquidity-events`, `/v1/transactions*`
- **Payments & Scoring**: `/v1/payments/score`, `/v1/payments`, `/v1/payments/{id}*`
- **Alerts, Cases & Evidence (Part 4)**: `/v1/alerts*`, `/v1/cases*`, `/v1/cases/{id}/evidence`, `/v1/evidence/{id}/download`, `/v1/admin/evidence/{id}:scan-result`
- **Holds (Simulated) & SOP**: `/v1/holds*`, `/v1/reports/sop-mis`, `/v1/reports/sop-breaches`
- **Complaints, Traces & Graph**: `/v1/complaints`, `/v1/traces*`, `/v1/trace-recommendations/*`, `/v1/graph/accounts/{id}/neighbourhood`
- **AI Investigator & Reports**: `/v1/investigator/*`, `/v1/reports/str*`, `/v1/reports/ncrp*`, `/v1/audit*`
- **Consortium Simulation**: `/v1/consortium/*`
- **Internal & Dev Scenarios**: `/internal/jobs/tick`, `/v1/dev/scenarios/{name}:run` (non-prod gated)
