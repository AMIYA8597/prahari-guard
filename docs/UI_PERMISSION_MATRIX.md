# PRAHARI — UI Permission Matrix

> **UI Milestone 0 Deliverable** | Synchronized 1:1 with `backend/src/prahari/domain/authz.py` (`Role` & `Permission`).

## Role-to-Permission Mapping (Authoritative Backend Contract)

| Capability / UI Surface | Required Backend Permission(s) | ANALYST | NODAL_OFFICER | COMPLIANCE_OFFICER | BANK_ADMIN | AUDITOR | CONSORTIUM_OPERATOR | PLATFORM_ADMIN |
| --- | --- | :-: | :-: | :-: | :-: | :-: | :-: | :-: |
| Dashboard Overview (scoped widgets) | Any active membership | Yes | Yes | Yes | Yes | Yes | Yes | Yes |
| Alerts List & Detail | `alerts:read` | Yes | Yes | Yes | Yes | Yes | — | — |
| Dismiss Alert | `cases:write` | Yes | Yes | Yes | — | — | — | — |
| Payments List & Detail | `payments:read` | Yes | Yes | Yes | Yes | Yes | — | — |
| Release / Decline Held Payment | `payments:review` | Yes | Yes | — | — | — | — | — |
| Payer App Simulator (`POST /payments/score`) | `payments:score` (machine/dev) | —* | —* | —* | —* | —* | — | — |
| Cases List, Detail & Mule Profile | `cases:read` | Yes | Yes | Yes | Yes | Yes | — | — |
| Assign Case | `cases:assign` | Yes | Yes | Yes | — | — | — | — |
| Add Note / Close Case | `cases:write` | Yes | Yes | Yes | — | — | — | — |
| Graph Explorer | `graph:read` | Yes | Yes | Yes | Yes | Yes | — | — |
| View Fund Traces & Recommendations | `traces:read` | Yes | Yes | Yes | Yes | Yes | — | — |
| File Complaint (`POST /complaints`) | `complaints:write` | Yes | Yes | — | — | — | — | — |
| Accept / Reject Trace Recommendation | `traces:act` | Yes | Yes | — | — | — | — | — |
| Holds List, Detail & Timeline | `holds:read` | Yes | Yes | Yes | Yes | Yes | — | — |
| Propose Hold | `holds:propose` | Yes | Yes | Yes | — | — | — | — |
| Approve / Second-Approve / Reject Hold | `holds:approve` (distinct user) | — | Yes | Yes | — | — | — | — |
| Record Customer Explanation / LEA Instruction | `holds:record` | — | Yes | Yes | — | — | — | — |
| Final Hold Decision (`REMOVE`/`CONTINUE_AND_REPORT`/`COMPLY_LEA`) | `holds:decide` | — | Yes | Yes | — | — | — | — |
| Read Investigator Evidence Bundle | `investigator:read_evidence` | —* | —* | —* | —* | —* | — | — |
| Submit AI Draft (`POST /drafts`) | `investigator:write_draft` | —* | —* | —* | —* | —* | — | — |
| Approve / Reject AI Draft | `investigator:review_draft` | — | Yes | Yes | — | — | — | — |
| SOP MIS & Breaches Reports | `reports:read` | — | Yes | Yes | Yes | Yes | — | — |
| Create / Approve / Export STR | `reports:export_str` | — | — | Yes | — | — | — | — |
| Create / Export NCRP | `reports:export_ncrp` | — | — | Yes | — | — | — | — |
| Consortium Clusters & Networks | `consortium:operate` | — | — | — | — | — | Yes | Yes |
| Audit Logs & Chain Verification | `audit:read` | — | — | Yes | Yes | Yes | — | Yes |
| Manage Users & API Clients | `admin:users`, `admin:api_clients` | — | — | — | Yes | — | — | Yes |
| Manage & Approve Policies | `admin:policies`, `admin:policies_approve` | — | — | — | Yes | — | — | Yes |
| Model Inventory & Promotion | `admin:models` | — | — | — | Yes | — | — | Yes |
| Risk Feeds & Tenants Admin | `admin:risk_feeds`, `admin:tenants` | — | — | — | — | — | — | Yes |
| Dev Scenario Runner (`ENV=dev/demo`) | `dev:scenarios` | — | — | — | Yes | — | — | Yes |

\* Note: In `authz.py`, `payments:score`, `investigator:read_evidence`, and `investigator:write_draft` are machine/service scopes (granted to API clients or test principals). The UI gates buttons strictly on `principal.permissions.includes(perm)` returned by `GET /v1/me`.
