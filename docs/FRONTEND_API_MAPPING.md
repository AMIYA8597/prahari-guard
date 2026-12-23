# PRAHARI — Frontend API Contract Mapping (Part 1 & Part 2)

> **UI Milestone 0 Deliverable** | Verified directly against `docs/openapi.json` (OpenAPI 3.1.0), `backend/src/prahari/api/v1/*.py`, and `ai/`.

---

## 1. Existing Part 1 FastAPI Endpoints Mapped to Frontend Modules

### 1.1 Identity, Session & Admin Auth (`admin_auth.py`)
| Method & Path | Permission | Frontend Usage |
| --- | --- | --- |
| `GET /v1/me` | Any authenticated user | Load `principal_id`, `tenant_id`, `tenant_code`, `tenant_kind`, `roles[]`, `permissions[]`, `display_name` |
| `GET /v1/admin/memberships` | `admin:users` | List tenant user role memberships (`/dashboard/admin/users`) |
| `POST /v1/admin/memberships` | `admin:users` | Assign/update user role and active status (`/dashboard/admin/users`) |
| `GET /v1/admin/api-clients` | `admin:api_clients` | List tenant machine API clients (`/dashboard/admin/users` or `/settings`) |
| `POST /v1/admin/api-clients` | `admin:api_clients` | Issue new API client (displays one-time secret modal) |
| `POST /v1/admin/api-clients/{client_id}:revoke` | `admin:api_clients` | Revoke active API client |

### 1.2 Health & Metadata (`health.py`)
| Method & Path | Permission | Frontend Usage |
| --- | --- | --- |
| `GET /health/live` | Public | Backend liveness check |
| `GET /health/ready` | Public | DB + Redis readiness indicator on Dashboard system health |
| `GET /version` | Public | Display backend version in footer / diagnostics |

### 1.3 Payments & Payer-Side APP Protection (`payments.py`, `customers.py`)
| Method & Path | Permission | Frontend Usage |
| --- | --- | --- |
| `GET /v1/payments` | `payments:read` | Paginated payment decision list (`?state=&limit=&cursor=`) |
| `GET /v1/payments/{decision_id}` | `payments:read` | Payment detail + timeline (`PaymentDecisionDetailOut`) |
| `POST /v1/payments/score` | `payments:score` | Interactive Payer APP Warning Simulator (with `ENV=dev/demo` or machine/test flow) |
| `POST /v1/payments/{decision_id}/review` | `payments:review` | Analyst `RELEASE` / `DECLINE` on `UNDER_REVIEW` payments |
| `POST /v1/payments/{decision_id}/cancel` | `payments:customer` | Customer lag cancellation simulation |
| `POST /v1/payments/{decision_id}/trusted-confirmation` | `payments:customer` | Customer trusted-contact confirmation simulation |
| `POST /v1/payments/{decision_id}/outcome` | `payments:outcome` | Rail settlement outcome (`EXECUTED` / `FAILED`) |
| `GET /v1/customers/{customer_ref}/notices` | `payments:customer` | Simulated customer in-app notice inbox |
| `PUT /v1/customers/{customer_ref}/controls` | `customers:controls` | Customer kill switch toggle (simulator) |
| `PUT /v1/customers/{customer_ref}/trusted-contact` | `customers:controls` | Enroll trusted contact (24h cooling) |
| `DELETE /v1/customers/{customer_ref}/trusted-contact` | `customers:controls` | Revoke trusted contact |
| `POST /v1/customers/{customer_ref}/payees/whitelist` | `customers:controls` | Whitelist payee (24h cooling) |

### 1.4 Alerts, Cases & Mule Profiles (`cases.py`)
| Method & Path | Permission | Frontend Usage |
| --- | --- | --- |
| `GET /v1/alerts` | `alerts:read` | Paginated alerts queue (`?status=&limit=&cursor=`) |
| `POST /v1/alerts/{alert_id}:dismiss` | `cases:write` | Dismiss alert with mandatory reason |
| `GET /v1/cases` | `cases:read` | Paginated investigation case list (`?status=&limit=&cursor=`) |
| `GET /v1/cases/{case_id}` | `cases:read` | Case detail: `case`, `alerts`, `notes`, `timeline` |
| `POST /v1/cases/{case_id}:assign` | `cases:assign` | Assign case with optimistic `version` |
| `POST /v1/cases/{case_id}/notes` | `cases:write` | Append immutable investigation note |
| `POST /v1/cases/{case_id}:close` | `cases:write` | Close case (`CLOSED_*`) with reason + optimistic `version` |
| `GET /v1/accounts/{account_id}/mule-profile` | `cases:read` | Account mule profile (`MuleProfileOut`: score, model, `top_reasons`, 11 behavioural features) |

### 1.5 Graph Explorer, Complaints & Golden-Hour Tracing (`trace.py`)
| Method & Path | Permission | Frontend Usage |
| --- | --- | --- |
| `GET /v1/graph/accounts/{account_id}/neighbourhood` | `graph:read` | Bounded Cytoscape neighbourhood (`?hops=1..3&since=`), returns `nodes[]`, `edges[]`, `truncated` |
| `POST /v1/complaints` | `complaints:write` | Initiate complaint + golden-hour trace (`HAIRCUT`, `FIFO`, `LIFO`) -> returns `trace_id` |
| `GET /v1/traces/{trace_id}` | `traces:read` | Trace summary, seed/recoverable/exited/untraceable paise, `truncated`, `summary` |
| `GET /v1/traces/{trace_id}/recommendations` | `traces:read` | Ranked recovery hold recommendations (`hop`, `tainted_paise`, `recoverable_paise`, `rank`, `status`, `hold_id`) |
| `POST /v1/trace-recommendations/{rec_id}:accept` | `traces:act` | Accept recommendation -> creates `PROPOSED` hold (`hold_id`) |
| `POST /v1/trace-recommendations/{rec_id}:reject` | `traces:act` | Reject recommendation with reason |

### 1.6 SOP Holds & Regulatory MIS (`holds.py`)
| Method & Path | Permission | Frontend Usage |
| --- | --- | --- |
| `GET /v1/holds` | `holds:read` | Paginated debit-hold queue (`?state=&limit=&cursor=`) |
| `POST /v1/holds` | `holds:propose` | Propose amount-level or account-level synthetic hold |
| `GET /v1/holds/{hold_id}` | `holds:read` | Full hold detail, SOP deadlines, `notices[]`, `version` |
| `GET /v1/holds/{hold_id}/timeline` | `holds:read` | Append-only `HoldEventOut[]` history |
| `POST /v1/holds/{hold_id}:approve` | `holds:approve` | First approval (maker-checker enforced) |
| `POST /v1/holds/{hold_id}:second-approve` | `holds:approve` | Second approval for `ACCOUNT`-scope holds |
| `POST /v1/holds/{hold_id}:reject` | `holds:approve` | Reject proposed hold with remarks |
| `POST /v1/holds/{hold_id}/explanations` | `holds:record` | Record customer explanation (`BRANCH`/`EMAIL`/`IN_APP`/`LETTER`) |
| `POST /v1/holds/{hold_id}:decide` | `holds:decide` | Final SOP decision (`REMOVE`, `CONTINUE_AND_REPORT`, `COMPLY_LEA`) |
| `POST /v1/holds/{hold_id}/lea-instructions` | `holds:record` | Record LEA instruction (`CONTINUE_HOLD`, `RELEASE`, `HOLD_ACCOUNT`) |
| `GET /v1/reports/sop-mis` | `reports:read` | SOP MIS counts & held paise (`?format=json\|csv`) |
| `GET /v1/reports/sop-breaches` | `reports:read` | Paginated SOP deadline breaches (`?format=json\|csv`) |

### 1.7 Consortium Hub (`consortium.py`)
| Method & Path | Permission | Frontend Usage |
| --- | --- | --- |
| `GET /v1/consortium/clusters` | `consortium:operate` | Paginated DSU clusters (`?risk_level=&limit=&cursor=`) |
| `GET /v1/consortium/clusters/{cluster_id}` | `consortium:operate` | Cluster members (pseudonymous `net_id` hex digests only) |
| `POST /v1/consortium/lookup` | `consortium:lookup` | Batch pseudonymous `net_id` lookup (up to 500) |
| `POST /v1/consortium/signals` | `consortium:share` | Share pseudonymous signal (`MULE_SUSPECT`, `MULE_CONFIRMED`, etc.) |

### 1.8 Investigator, Reports & Audit (`investigator.py`)
| Method & Path | Permission | Frontend Usage |
| --- | --- | --- |
| `GET /v1/investigator/cases/{case_id}/evidence-bundle` | `investigator:read_evidence` | Fetch stable `EV:<KIND>:<id>` items for case investigation |
| `POST /v1/investigator/cases/{case_id}/drafts` | `investigator:write_draft` | Persist grounded AI draft (validates `EV:` IDs -> `422 unknown_evidence` if invalid) |
| `POST /v1/investigator/drafts/{draft_id}:approve` | `investigator:review_draft` | Human approval of draft |
| `POST /v1/investigator/drafts/{draft_id}:reject` | `investigator:review_draft` | Human rejection of draft |
| `POST /v1/reports/str` | `reports:export_str` | Create DRAFT synthetic STR for case |
| `POST /v1/reports/str/{report_id}:approve` | `reports:export_str` | Maker-checker approval (`DRAFT -> READY`) |
| `GET /v1/reports/str/{report_id}/export` | `reports:export_str` | Export STR JSON payload |
| `POST /v1/reports/ncrp/{hold_id}` | `reports:export_ncrp` | Create synthetic NCRP report for hold |
| `GET /v1/reports/ncrp/{report_id}/export` | `reports:export_ncrp` | Export NCRP JSON payload |
| `GET /v1/audit` | `audit:read` | Read-only hash-chained audit logs (`?entity_type=&entity_id=&limit=`) |
| `POST /v1/audit:verify` | `audit:read` | Verify SHA-256 audit hash-chain integrity |

### 1.9 Admin Policies, Models & Dev Scenarios (`admin_policies.py`, `admin_models.py`, `admin_risk_feeds.py`, `dev_scenarios.py`)
| Method & Path | Permission | Frontend Usage |
| --- | --- | --- |
| `GET /v1/admin/policies` | `admin:policies` | List tenant policies + simulation results |
| `POST /v1/admin/policies` | `admin:policies` | Create policy draft |
| `PUT /v1/admin/policies/{version}` | `admin:policies` | Update policy draft |
| `POST /v1/admin/policies/{version}:simulate` | `admin:policies` | Run policy simulation |
| `POST /v1/admin/policies/{version}:approve` | `admin:policies` + `admin:policies_approve` | Approve policy (maker-checker) |
| `POST /v1/admin/policies/{version}:activate` | `admin:policies` + `admin:policies_approve` | Activate policy |
| `POST /v1/admin/policies/{version}:shadow` | `admin:policies` | Put policy into shadow mode |
| `GET /v1/admin/models` | `admin:models` | List registered models (`name`, `version`, `kind`, `format`, `metrics`, `status`) |
| `POST /v1/admin/models` | `admin:models` | Register model metadata |
| `POST /v1/admin/models/{model_id}:promote` | `admin:models` | Promote model to champion |
| `POST /v1/admin/risk-feeds/mobile` | `admin:risk_feeds` | Ingest mobile risk feed (admin) |
| `POST /v1/admin/risk-feeds/revoked-mobiles` | `admin:risk_feeds` | Ingest revoked mobiles feed (admin) |
| `POST /v1/dev/scenarios/{name}:run` | `dev:scenarios` (`ENV in (dev, demo)`) | Run deterministic synthetic demo scenarios (`digital_arrest`, `mule_ring`, `kirana_fp_guard`) |

---

## 2. Part 2 AI Artifacts & Contracts Consumed

1. **Model Manifests (`ai/artifacts/manifests/*.manifest.json`):** `payer-lgbm-v1`, `mule-xgb-tabular-v1`, `mule-hybrid-v1` — provides training periods, dataset versions, calibration Brier/ECE, threshold profiles, ONNX parity, and approval state.
2. **Evaluation Summary (`ai/artifacts/reports/full_evaluation_summary.json`):** Synthetic ScamWorld ablation ladders (`A0`..`A2c`, `A3`..`A6`, `GraphSAGE` vs `GAT`), CPU latency percentiles, RAG evaluation (`Hit@k`, `MRR`, `filter_compliance_rate`), and Investigator benchmark results.
3. **Drift Report (`ai/artifacts/reports/payer_drift_amount_smurfing.json`):** Feature PSI/KS, prediction drift, calibration health, concept drift, latency health, and governed retraining recommendation (`requires_human_approval: true`, `auto_retrain_triggered: false`).
4. **AI Investigator Contract (`ai/investigator/schemas.py`):** `InvestigationRequest`, `InvestigationDraftOutput` (`claims[]`, `evidence_ids_used[]`, `policy_citations[]`, `conflicting_signals[]`, `missing_evidence[]`, `injection_attempts_detected[]`, `blocked_actions_attempted[]`, `requires_human_review: true`).

---

## 3. Recorded Part 1 API Dependencies & Honest UI Handling

These endpoints were missing from Part 1 when the UI was built, so each screen uses documented endpoints or disables the unbacked capability (no invented or mocked data).

> **Status 2026-12-13 (checked against `docs/openapi.json` and `web/src`):** the API now exposes every endpoint in this table except `GET /v1/notifications` and `GET /v1/search`, and the UI uses them:
>
> | Endpoint | Screen | Now |
> | --- | --- | --- |
> | `GET /v1/dashboard/summary` | Dashboard KPI cards | Exact tenant-scoped counts (open alerts, open cases, payments under review, proposed/approved holds, quarantined evidence). Lists and charts still use bounded first-page queries; if the summary fails, cards fall back to page counts marked `+` (`lib/utils/kpi.ts`). |
> | `GET /v1/me/tenants` | Institution switcher (`components/layout/TenantSwitcher.tsx`) | Lists the caller's memberships; manual code entry only when the list cannot be loaded. |
> | `GET /v1/accounts` | `/dashboard/accounts` | Cursor-paginated account directory (`cases:read`), plus UUID lookup. |
> | `GET /v1/traces` | `/dashboard/fund-tracing` | Latest 50 traces with a status filter. |
> | `GET /v1/reports/str`, `GET /v1/reports/ncrp` | `/dashboard/reports` | Filed STR and NCRP lists (`reports:read`, `components/reports/FiledReportsCard.tsx`); refreshed after create/approve. |
> | `GET /v1/admin/tenants` | `/dashboard/admin/institutions` | Registry from the API (`admin:users`); the hardcoded seed table was removed. |
> | `GET /v1/alerts/{id}`, `GET /v1/investigator/cases/{id}/drafts` | Alert detail, investigator panel | Already wired. |
>
> The table below records how each screen coped before these endpoints existed; `GET /v1/notifications` and `GET /v1/search` still use the fallbacks described.

| Missing Capability | Impacted Screen | How Handled Truthfully |
| --- | --- | --- |
| `GET /v1/me/tenants` | Institution Switcher | Multi-tenant users can select/enter authorized tenant codes stored in session context and verified via `GET /v1/me` (`X-Prahari-Tenant`); documented for Part 1 addition |
| `GET /v1/dashboard/summary` | Dashboard Command Centre | Uses bounded first-page queries (`limit=50`) on `/v1/alerts`, `/v1/cases`, `/v1/payments`, `/v1/holds` (showing `50+` when `has_more=true`) + `/v1/reports/sop-mis` & `/v1/reports/sop-breaches` when `reports:read` is permitted |
| `GET /v1/accounts` (list) | `/dashboard/accounts` | Provides direct pseudonymous Account UUID lookup + deep-links discovered from alerts, cases, holds, payments, graph, and traces; full account directory flagged pending Part 1 |
| `GET /v1/alerts/{id}` & `POST /v1/cases` | `/dashboard/alerts/[alertId]` | Resolves alert from paginated `/v1/alerts` + linked `/v1/payments/{decision_id}` + `/v1/accounts/{id}/mule-profile` + `/v1/cases/{case_id}`. Manual case creation button is hidden/disabled until `POST /v1/cases` is added in Part 1 |
| `GET /v1/traces` (list) | `/dashboard/fund-tracing` | Supports initiating a new trace via `POST /v1/complaints` (which returns `trace_id`) and opening any trace by `trace_id` (`/dashboard/fund-tracing/[traceId]`) |
| `GET /v1/investigator/cases/{id}/drafts` & HTTP LangGraph runner | `InvestigatorPanel.tsx` | Fetches real `/evidence-bundle`, builds/validates claims against real `EV:` IDs, persists drafts via `POST /drafts`, approves/rejects via `:approve`/`:reject`; live LLM invocation bridge is behind `NEXT_PUBLIC_FF_AI_INVESTIGATION_ASSIST` and reports unavailable cleanly if no bridge is configured |
| `GET /v1/reports/str` & `GET /v1/reports/ncrp` (list) | `/dashboard/reports` | Implements SOP MIS & SOP Breaches tables/CSV exports (`GET /v1/reports/sop-mis`, `/sop-breaches`), plus STR/NCRP creation/approval/export workflows by ID |
| `GET /v1/notifications` & Realtime table | `/dashboard/notifications`, `NotificationBell` | Aggregates live actionable queue items from permitted backend endpoints (`/v1/alerts?status=OPEN`, `/v1/holds?state=PROPOSED`, `/v1/reports/sop-breaches`); no fake push messages |
| `GET /v1/search` | Global Search | Keyword/ID search across fetched pages + direct UUID route jump (`/alerts/`, `/payments/`, `/accounts/`, `/cases/`, `/traces/`, `/holds/`, `/graph/`) |
| `GET /v1/admin/tenants` | `/dashboard/admin/institutions` | Displays active tenant context from `/v1/me` and synthetic bank directory context (`PRBA`, `PRBB`, `PRBC`, `PRHUB`, `PLATFORM`) |
