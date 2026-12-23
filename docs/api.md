# Prahari Backend — API Specification (v1.0)

> Source: PRAHARI Layer 1 Backend Master Prompt Pack — Block S, Section S10.

## S10. API specification

### S10.1 Conventions

- Base path `/v1`; JSON only; `snake_case` fields; amounts in `*_paise` integers; times RFC 3339 with offset.
- Errors: RFC 9457 `application/problem+json` with `type` = `urn:prahari:problem:<code>`, `title`, `status`, `detail`, `instance` (request id), and `errors[]` for validation.
- Headers in: `Authorization`, `X-Request-Id` (optional; generated if absent), `Idempotency-Key`, signing headers for machines. Headers out: `X-Request-Id`, `Server-Timing` (scoring), `RateLimit-*`, `Retry-After`.
- Pagination: `?limit=&cursor=`; response `{items, next_cursor, has_more}`.
- Versioning: additive changes only within `/v1`; breaking changes need `/v2`.
- OpenAPI exported to `docs/openapi.json` by CI and diffed on every PR.

### S10.2 Error catalogue

`validation_error 422` · `unauthenticated 401` · `forbidden 403` · `not_found 404` · `conflict 409` · `idempotency_conflict 409` · `idempotency_in_progress 409` · `invalid_state_transition 409` · `sop_violation 422` · `unknown_evidence 422` · `policy_invalid 422` · `payload_too_large 413` · `rate_limited 429` · `dependency_unavailable 503` · `internal_error 500` (no stack traces in responses).

### S10.3 Endpoint catalogue

| Method & path | Permission | Notes | Phase |
| --- | --- | --- | --- |
| `GET /health/live` · `GET /health/ready` · `GET /version` | public | ready checks DB + Redis | B2 |
| `GET /metrics` | `METRICS_TOKEN` bearer | Prometheus | B2 |
| `GET /v1/me` | any user | memberships, permissions | B3 |
| `POST /v1/admin/api-clients` · `GET` · `POST /{client_id}:revoke` | `admin:api_clients` | key shown once | B3 |
| `GET/POST /v1/admin/memberships` | `admin:users` | assign roles to Supabase users | B3 |
| `PUT /v1/customers/{external_ref}` | `ingest:write` | upsert; PII encrypted | B4 |
| `PUT /v1/accounts/{account_ref}` · `POST /v1/accounts/{ref}/vpas` | `ingest:write` | declared profile required | B4 |
| `POST /v1/liquidity-events` | `ingest:write` | FD break, loan top-up | B4 |
| `POST /v1/transactions` · `POST /v1/transactions:batch` (≤ 1,000) | `ingest:write` | both legs; idempotent on `txn_ref` | B4 |
| `POST /v1/admin/risk-feeds/mobile` · `/revoked-mobiles` | `admin:risk_feeds` | bulk, network-level | B4 |
| `POST /v1/payments/score` | `payments:score` | critical path | B6 |
| `POST /v1/payments/{decision_id}/outcome` | `payments:outcome` | EXECUTED / FAILED | B6 |
| `POST /v1/payments/{decision_id}/cancel` | `payments:customer` | during lag | B6 |
| `POST /v1/payments/{decision_id}/trusted-confirmation` | `payments:customer` | confirm/reject | B6 |
| `POST /v1/payments/{decision_id}/review` | `payments:review` | release/decline under review | B6 |
| `GET /v1/payments/{decision_id}` · `GET /v1/payments?…` | `payments:read` | includes timeline | B6 |
| `PUT /v1/customers/{ref}/controls` | `customers:controls` | kill switch | B6 |
| `PUT /v1/customers/{ref}/trusted-contact` · `DELETE` | `customers:controls` | 24 h cooling | B6 |
| `POST /v1/customers/{ref}/payees/whitelist` | `customers:controls` | cooling period | B6 |
| `GET/POST/PUT /v1/admin/policies…` · `POST /{v}:simulate` · `POST /{v}:approve` · `POST /{v}:activate` · `POST /{v}:shadow` | `admin:policies` (+ `admin:policies_approve`) | maker-checker | B6 |
| `GET /v1/admin/models` · `POST` · `POST /{id}:promote` | `admin:models` | registry | B6 |
| `POST /internal/jobs/tick` | tick signature | drains queue, sweepers | B7 |
| `GET /v1/alerts` · `POST /v1/alerts/{id}:dismiss` | `alerts:read` / `cases:write` | | B8 |
| `GET /v1/cases` · `GET /{id}` · `POST /{id}:assign` · `POST /{id}/notes` · `POST /{id}:close` | `cases:*` | optimistic locking | B8 |
| `GET /v1/accounts/{id}/mule-profile` | `cases:read` | features + score + reasons | B8 |
| `POST /v1/holds` (propose) | `holds:propose` | | B9 |
| `POST /v1/holds/{id}:approve` · `:second-approve` · `:reject` | `holds:approve` | distinct users | B9 |
| `POST /v1/holds/{id}/explanations` | `holds:record` | branch/app intake | B9 |
| `POST /v1/holds/{id}:decide` | `holds:decide` | REMOVE / CONTINUE_AND_REPORT / COMPLY_LEA | B9 |
| `POST /v1/holds/{id}/lea-instructions` | `holds:record` | | B9 |
| `GET /v1/holds` · `GET /{id}` · `GET /{id}/timeline` | `holds:read` | | B9 |
| `GET /v1/customers/{ref}/notices` | `payments:customer` | in-app inbox (simulated channel) | B9 |
| `GET /v1/reports/sop-mis` · `GET /v1/reports/sop-breaches` | `reports:read` | CSV/JSON | B9 |
| `POST /v1/complaints` | `complaints:write` | queues trace | B10 |
| `GET /v1/traces/{id}` · `GET /v1/traces/{id}/recommendations` | `traces:read` | tenant sees own recommendations | B10 |
| `POST /v1/trace-recommendations/{id}:accept` · `:reject` | `traces:act` | accept → hold proposal | B10 |
| `GET /v1/graph/accounts/{id}/neighbourhood?hops=&since=` | `graph:read` | nodes/edges for UI | B10 |
| `POST /v1/consortium/signals` | `consortium:share` | net_ids only | B11 |
| `POST /v1/consortium/lookup` (≤ 500 ids) | `consortium:lookup` | | B11 |
| `GET /v1/consortium/clusters` · `GET /v1/consortium/clusters/{id}` | `consortium:operate` | hub only | B11 |
| `GET /v1/investigator/cases/{id}/evidence-bundle` | `investigator:read_evidence` | stable evidence IDs | B12 |
| `POST /v1/investigator/cases/{id}/drafts` | `investigator:write_draft` | validates evidence IDs | B12 |
| `POST /v1/investigator/drafts/{id}:approve` · `:reject` | `investigator:review_draft` | human only | B12 |
| `POST /v1/reports/str` · `POST /v1/reports/str/{id}:approve` · `GET /{id}/export` | `reports:export_str` | maker-checker | B12 |
| `POST /v1/reports/ncrp/{hold_id}` · `GET /{id}/export` | `reports:export_ncrp` | | B12 |
| `GET /v1/audit?entity=…` · `POST /v1/audit:verify?from_seq=&limit=` | `audit:read` | verify is windowed: `limit` ≤ 20,000 (default 5,000); response `next_from_seq` is set until the chain end | B12 |
| `GET /v1/dashboard/summary` | any authenticated principal; each counter only when the matching read permission is held | `mode`: `live` / `demo` (from `tenants.demo_mode`) / `in_memory` (test fakes) | B13 |
| `POST /v1/dev/scenarios/{name}:run` | `dev:scenarios`, only when `ENV in (dev, demo)` | deterministic seeds | B13 |

### S10.4 Key schemas

**Score request** (`POST /v1/payments/score`):
```json
{
  "txn_ref": "PRBA-UPI-20261204-000001",
  "rail": "UPI",
  "initiated_at": "2026-12-04T09:15:02.123+05:30",
  "payer": { "account_ref": "ACC-PRBA-000001", "customer_ref": "CIF-PRBA-000001" },
  "payee": { "kind": "VPA", "vpa": "rahul.k@prbb", "ifsc": null, "account_number": null, "verified_merchant": false },
  "amount_paise": 48000000,
  "channel": "MOBILE_APP",
  "session": {
    "device_id": "dev-7f3a9c1e2b",
    "new_device": false,
    "on_active_call": true,
    "call_duration_seconds": 2400,
    "screen_share_active": false,
    "remote_access_app_present": false
  }
}
```
Raw identifiers travel only inside signed TLS requests; the backend immediately converts them to blind indexes / net_ids (and encrypted values where storage is required).

**Score response:**
```json
{
  "decision_id": "01938a2e-…",
  "action": "TRUSTED_CONFIRM",
  "obligations": ["DELAY", "TRUSTED_CONFIRM", "WARN"],
  "delay_seconds": 3600,
  "confirm_expires_at": "2026-12-04T10:15:02+05:30",
  "payer_risk": { "score": 0.8581, "band": "HIGH", "model": "baseline_payer@1.0.0" },
  "payee_risk": { "score": 0.75, "band": "HIGH", "basis": "consortium", "consortium_level": "SUSPECT" },
  "reasons": ["ON_ACTIVE_CALL", "LIQUIDITY_EVENT_72H", "AMOUNT_SPIKE", "FIRST_TIME_PAYEE", "TRUSTED_PERSON_REQUIRED", "RBI_APP_LAG"],
  "customer_message": { "template_id": "SCAM_WARNING_ON_CALL", "language": "bn", "text": "<rendered>" },
  "policy_version": "2026.12.0",
  "degraded": false,
  "server_latency_ms": 23.4
}
```
(The numbers above are format examples only; real responses are computed.)

**Hold proposal:** `{account_id, scope, amount_paise?, basis, linked_txn_refs[], reason_codes[], justification?, case_id?}` → `201 {hold_id, state:"PROPOSED", effective_amount_paise}`.

**Hold decision:** `{decision: "REMOVE"|"CONTINUE_AND_REPORT"|"COMPLY_LEA", reason, version}` → `200 {state, next_deadline_at, notices:[…]}`.

**Complaint:** `{complaint_ref, customer_ref, reported_at, txn_rrns[], total_amount_paise, narrative?}` → `202 {complaint_id, trace_id, status:"QUEUED"}`.

**Evidence bundle:** `{case_id, generated_at, items:[{evidence_id:"EV:TXN:<uuid>", kind:"TRANSACTION", summary, data:{…}}, …]}`; evidence ID kinds: `TXN`, `DECISION`, `MULEFEAT`, `MULESCORE`, `ALERT`, `HOLD`, `HOLDEVT`, `TRACE`, `TRACEREC`, `CONSORTIUM`, `NOTE`, `SOPRULE`.

**Draft:** `{kind, language, model, prompt_version, content:{claims:[{text, evidence_ids:[…]}], body}}` → `201` or `422 unknown_evidence` listing offending IDs.

### S10.5 Outbound webhooks (to bank systems)

Events: `payment.released`, `payment.declined`, `payment.expired`, `hold.placed`, `hold.released`, `trace.completed`. Body `{id, type, created_at, tenant_code, data}`. Header `X-Prahari-Webhook-Signature: t=<unix>,v1=<hex HMAC_SHA256(secret, t + "." + body)>`. Delivery by job with retries (S9.14). Destination URLs per tenant must be `https://` (http allowed only when `ENV` is `dev` or `test`), must resolve only to globally routable addresses (SSRF guard), and come from the operator-managed `WEBHOOK_ENDPOINTS_JSON` setting (never from job payloads).

### S10.6 Permission matrix

| Permission | ANALYST | NODAL_OFFICER | COMPLIANCE_OFFICER | BANK_ADMIN | AUDITOR | CONSORTIUM_OPERATOR | PLATFORM_ADMIN |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `alerts:read`, `cases:read`, `payments:read`, `holds:read`, `graph:read`, `traces:read` | ✓ | ✓ | ✓ | ✓ | ✓ | — | — |
| `cases:write`, `cases:assign` | ✓ | ✓ | ✓ | — | — | — | — |
| `payments:review` | ✓ | ✓ | — | — | — | — | — |
| `holds:propose` | ✓ | ✓ | ✓ | — | — | — | — |
| `holds:approve`, `holds:record`, `holds:decide` | — | ✓ | ✓ | — | — | — | — |
| `traces:act`, `complaints:write` | ✓ | ✓ | — | — | — | — | — |
| `investigator:review_draft` | — | ✓ | ✓ | — | — | — | — |
| `reports:read` | — | ✓ | ✓ | ✓ | ✓ | — | — |
| `reports:export_str`, `reports:export_ncrp` | — | — | ✓ | — | — | — | — |
| `audit:read` | — | — | ✓ | ✓ | ✓ | — | ✓ |
| `admin:users`, `admin:api_clients`, `admin:policies`, `admin:policies_approve`, `admin:models` | — | — | — | ✓ | — | — | ✓ |
| `admin:risk_feeds`, `admin:tenants` | — | — | — | — | — | — | ✓ |
| `consortium:operate` | — | — | — | — | — | ✓ | ✓ |

`dev:scenarios` is granted to `BANK_ADMIN` and `PLATFORM_ADMIN` only when `ENV` is `dev` or `demo`; in `prod` the route is not mounted.

Machine scopes: bank orchestrator `payments:score, payments:outcome, payments:read`; PSP app backend `payments:customer, customers:controls`; core-banking feed `ingest:write, complaints:write`; bank consortium connector `consortium:share, consortium:lookup`; Layer 2 investigator service `investigator:read_evidence, investigator:write_draft` only. Maker-checker rules additionally require distinct users.
