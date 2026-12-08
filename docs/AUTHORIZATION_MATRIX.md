# PRAHARI — Authorization Matrix

> **Enforcement Layer:** `backend/src/prahari/domain/authz.py` + `backend/src/prahari/application/authz.py` (`authorize()`) + router dependencies (`require(Permission.*)`).
> **Cross-Tenant Policy:** Any resource belonging to another tenant returns `404 Not Found` (`R15`), never `403`. Frontend RBAC visibility controls (`web/src/lib/permissions/rbac.ts`) are UX helpers only and never trusted by the backend.

## 1. Role-to-Permission Matrix (Observed from `ROLE_PERMISSIONS`)

| Role | Tenant Kind | Permissions |
| --- | --- | --- |
| `ANALYST` | `BANK` | `alerts:read`, `cases:read`, `cases:write`, `cases:assign`, `payments:read`, `payments:review`, `holds:read`, `holds:propose`, `graph:read`, `traces:read`, `traces:act`, `complaints:write` |
| `NODAL_OFFICER` | `BANK` | All `ANALYST` permissions + `holds:approve`, `holds:record`, `holds:decide`, `investigator:review_draft`, `reports:read` |
| `COMPLIANCE_OFFICER` | `BANK` | `_READ_OPS` (`alerts/cases/payments/holds/graph/traces:read`) + `cases:write`, `cases:assign`, `holds:propose`, `holds:approve`, `holds:record`, `holds:decide`, `investigator:review_draft`, `reports:read`, `reports:export_str`, `reports:export_ncrp`, `audit:read` |
| `BANK_ADMIN` | `BANK` | `_READ_OPS` + `reports:read`, `audit:read`, `admin:users`, `admin:api_clients`, `admin:policies`, `admin:policies_approve`, `admin:models` (read-only view; mutations blocked by central `authorize()`) |
| `AUDITOR` | `BANK` | `_READ_OPS` + `reports:read`, `audit:read` (strictly read-only) |
| `CONSORTIUM_OPERATOR` | `CONSORTIUM_HUB` | `consortium:operate` |
| `PLATFORM_ADMIN` | `PLATFORM` | `audit:read`, `admin:users`, `admin:api_clients`, `admin:policies`, `admin:policies_approve`, `admin:models`, `admin:risk_feeds`, `admin:tenants`, `consortium:operate` |

## 2. Resource, Ownership & Separation-of-Duties (SoD) Rules (`evaluate_authorization`)

| Action | Resource Kind | Required Role / Permission | Central SoD & Isolation Constraints |
| --- | --- | --- | --- |
| `membership.upsert` | `membership` | `admin:users` | `BANK_ADMIN` can assign only `BANK_ASSIGNABLE_ROLES` (`ANALYST`, `NODAL_OFFICER`, `COMPLIANCE_OFFICER`, `BANK_ADMIN`, `AUDITOR`); cannot self-modify own memberships; cannot combine `NODAL_OFFICER` + `COMPLIANCE_OFFICER` on same user. |
| `api_client.create` | `api_client` | `admin:api_clients` | Requested scopes must be strict subset of `allowed_machine_scopes_for_issuer(actor)` (excludes platform/consortium/human-only permissions for bank issuers). |
| `model.register`, `model.promote` | `model` | `admin:models` + `PLATFORM_ADMIN` | Strictly restricted to `PLATFORM_ADMIN` inside `TenantKind.PLATFORM`; bank admins are blocked (`403`). |
| `policy.approve`, `policy.activate` | `policy` | `admin:policies_approve` | `policy.created_by != actor.user_id`; cannot reactivate `RETIRED` policy without independent approval (`SEC-006`). |
| `hold.approve`, `hold.second_approve` | `hold` | `holds:approve` | Proposer cannot approve own hold; `COMPLIANCE_OFFICER` + `NODAL_OFFICER` dual sign-off on high-value/full-freeze holds. |
| `draft.review` | `ai_draft` | `investigator:review_draft` | AI draft creator (`created_by`) cannot approve/reject own draft; human approval mandatory before narrative/STR export. |
| `str.approve`, `str.export` | `str_report` | `reports:export_str` | STR creator (`created_by`) cannot approve own STR draft; simulated export only. |
| `evidence.upload` | `evidence` | `cases:write` | Target case must exist in `actor.tenant_id` (`404` across tenants). |
| `evidence.read` | `evidence` | `cases:read` | File must belong to `actor.tenant_id` (`404` across tenants) AND have `quarantine_status == APPROVED` (`409` otherwise). |
| `evidence.scan` | `evidence` | `admin:users` | Manual quarantine override blocks self-approval (`uploaded_by != actor.principal_id`). |

## 3. Privileged MFA Enforcement

In `ENV=prod` (`REQUIRE_PRIVILEGED_MFA` defaults to `True` and cannot be disabled), `JwksVerifier` rejects `aal != "aal2"` tokens (`403 Forbidden`) whenever the acting principal holds any role in `PRIVILEGED_ROLES`: `PLATFORM_ADMIN`, `BANK_ADMIN`, `NODAL_OFFICER`, `COMPLIANCE_OFFICER`, or `CONSORTIUM_OPERATOR`.
