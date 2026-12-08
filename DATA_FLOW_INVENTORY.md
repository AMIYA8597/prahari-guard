# PRAHARI — Data Flow Inventory (Reconciled Milestones 2–5)

This inventory traces every verified end-to-end data flow across PRAHARI, storage tables, PII protection boundaries, synchronous vs asynchronous boundaries, and fallback mechanisms.

---

## Flow A: Real-Time Payer APP Scam Scoring & Alerting
1. **Ingress**: `web/` Payment Simulator or API client submits `POST /v1/payments/score` via BFF `/api/proxy/v1/payments/score` (injecting `Authorization: Bearer <jwt>` + `X-Prahari-Tenant`) or HMAC-signed headers.
2. **Security Gate**: `api/security.py` enforces GCRA pre-auth IP & principal rate limits -> validates JWT signature + `jti` revocation (`TokenRevocationStore`) -> validates Pydantic v2 DTO (`ConfigDict(extra="forbid")`, integer `amount_paise`).
3. **Feature & Model Evaluation**: Inside `tenant_tx(tenant_id)`, `PaymentScoringService` assembles features via `FeatureStorePort` (`memory`, `redis`, or `postgres`) -> scores via `get_payer_model`:
   - `PAYER_MODEL_PROVIDER=yaml` (default): `BaselinePayerModel` deterministic logistic heuristic (`config/models/baseline_payer_v1.yaml`).
   - `PAYER_MODEL_PROVIDER=onnx`: `AiPayerModelBridge` -> Part 2 `LocalPayerRiskProvider` (ONNX Runtime + JSON isotonic calibrator + TreeSHAP attribution) with automatic fail-closed fallback to `BaselinePayerModel` on missing/corrupt artifacts, schema mismatch, or runtime error.
4. **Persistence & Outbox (`db/`)**: Writes `payment_decisions` (immutable `feature_snapshot`), `payment_decision_events`, hash-chained `audit_log`, conditional `alerts` / `holds` (simulated), and `outbox` rows atomically in one transaction.
5. **Async Relay (`workers/`)**: Background worker (`FOR UPDATE SKIP LOCKED`) dispatches `SandboxedEnvironment` notices and simulated webhooks without blocking `/v1/payments/score`.

## Flow B: Alert Triage -> Case Creation -> Evidence Quarantine -> Grounded AI Investigator
1. **Alert Lookup & Case Promotion**: Analyst views `GET /v1/alerts/{alert_id}` -> promotes open alert via `POST /v1/cases` (optimistic/dedupe guarded `409` if already linked/dismissed), writing `cases`, `case_events`, `audit_log`, and `outbox`.
2. **Evidence Upload & Quarantine (Part 4 + Reconciled UI)**:
   - Analyst uploads `.pdf`/`.png`/`.jpg`/`.txt` via `POST /v1/cases/{id}/evidence`.
   - `domain/evidence.py` sanitizes filenames against traversal/null-bytes, sniffs magic bytes (`%PDF-`, PNG, JPEG, UTF-8 text; rejects executables/scripts/SVG), validates size, computes SHA-256, stores in isolated quarantine path (`QUARANTINED`), and appends audit log.
   - Admin submits scan verdict via `POST /v1/admin/evidence/{id}:scan-result` (`APPROVED` or `REJECTED`).
   - `GET /v1/evidence/{id}/download` fails closed (`409 Conflict`) unless `quarantine_status == APPROVED`, returning `X-Content-Type-Options: nosniff` + `Cache-Control: no-store`.
3. **AI Investigator (`GroundedInvestigatorAgent` Bridge)**:
   - `GET /v1/investigator/cases/{id}/evidence-bundle` produces sanitized canonical `EV:<KIND>:<id>` items.
   - `POST /v1/investigator/cases/{id}/drafts:generate` invokes `synthesize_grounded_draft(...)`: strips prompt-injection patterns -> calls Part 2 LangGraph `GroundedInvestigatorAgent` when installed (with deterministic bundle-grounded fallback) -> verifies every claim cites valid `EV:` IDs -> persists `[DRAFT — NON-BINDING]` in `ai_drafts` (`GET /v1/investigator/cases/{id}/drafts`).
   - Draft approval requires distinct human reviewer (`INVESTIGATOR_REVIEW_DRAFT`) via `:approve` / `:reject`.

## Flow C: Golden-Hour Trace -> Simulated Maker-Checker Hold -> Outbox Notice
1. **Complaint & Trace**: `POST /v1/complaints` records encrypted narrative (`AES-256-GCM`) and queues `traces` (`GET /v1/traces` lists tenant traces; `GET /v1/traces/{id}` inspects summary & recommendations).
2. **Hold Maker-Checker (Simulated)**: User A proposes hold (`POST /v1/holds`, integer `amount_paise`); distinct User B approves (`POST /v1/holds/{id}:approve`, same-user rejected by `SopViolationError`; concurrent stale `version` rejected by `409 ConflictError`). Account-level holds require secondary Compliance approval (`:second-approve`).
3. **Output**: Emits simulated notices & outbox webhook deliveries (`mode: "simulated"`).

## Flow D: Privacy-Preserving Consortium Simulation & Regulatory Draft Lists
- Banks (`PRBA`, `PRBB`, `PRBC`) share salted HMAC-SHA256 `net_id` indicators (`POST /v1/consortium/signals`).
- Redacted `[DRAFT — NON-BINDING]` STR and NCRP dossiers are created (`POST /v1/reports/str`, `POST /v1/reports/ncrp/{hold_id}`), listed (`GET /v1/reports/str`, `GET /v1/reports/ncrp`), and exported as JSON.

## Flow E: Authentication, Multi-Tenant BFF Cookies & Revocation
1. **Login**: `POST /api/auth/session` validates JWT via `/v1/me` and sets `httpOnly` `SameSite=Lax` cookies (`secure` conditioned on HTTPS transport so local HTTP `http://localhost:3010` works without downgrading TLS security).
2. **Tenant Switch**: `GET /v1/me/tenants` & `PATCH /api/auth/session` switch authorized tenants cleanly.
3. **Logout & Admin Session Revoke**: `DELETE /api/auth/session` calls `POST /v1/auth/logout` (recording `jti` until `exp`); admins can revoke all active sessions for a user in their tenant via `POST /v1/admin/users/{user_id}:revoke-sessions`.
