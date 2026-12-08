# PRAHARI — Incident Response, Monitoring & Recovery Playbooks

## 1. Security Event Detection & Alert Severity Tiers

Security-relevant events emit redacted structured JSON via `emit_security_event()` (`backend/src/prahari/core/logging.py`) and increment Prometheus counter `prahari_security_events_total{event,outcome}` (`backend/src/prahari/core/metrics.py`):

| Severity | Trigger Signals | Routing / Escalation |
| --- | --- | --- |
| **Critical** | Suspected credential/key compromise (`SEC` secret leak, exposed Supabase `service_role` / `PII_ENCRYPTION_KEYS`), suspected cross-tenant data exposure, or `verify_audit_chain` break | Immediate page to Security Lead + Platform Admin + Compliance Officer |
| **High** | Repeated privilege escalation or `mfa_aal2_required` denials (`authorization_denied`), `evidence_malware_rejected` bursts, abnormal bulk STR/CSV export attempts | 15-minute alert to SOC / Bank Admin |
| **Medium** | Sustained `prahari_rate_limited_total` spikes on `/v1/graph/`, `/v1/investigator/`, or pre-auth endpoints; fail-closed `evidence_quarantined_fail_closed` backlog | Triage queue review within 4 hours |
| **Low** | Isolated single-request validation/403 denials or advisory dependency scan notices | Daily security digest review |

## 2. Incident Response Playbooks (Section 19.3)

Every playbook follows: **Detection → Containment → Investigation → Recovery → Communication → Evidence Preservation → Post-Incident Review**.

1. **Leaked Machine API Key (`prk_*`):**
   - *Detection:* Secret scanner (`gitleaks` / `detect-secrets`), anomalous `api_clients.last_used_at`, or off-IP HMAC failure spikes.
   - *Containment:* Revoke API client (`DELETE /v1/admin/api-clients/{id}`) immediately; verify `api_clients.revoked_at` set.
   - *Investigation & Recovery:* Query `audit_log` & `request_nonces` for `actor_id=api_client:{id}`; rotate compromised key by issuing a replacement client with narrowest scopes; verify no unauthorized writes occurred; preserve audit snapshots.
2. **Supabase `service_role` Key Exposure:**
   - *Detection:* Secret scan hit or unexpected RLS-bypass DB session.
   - *Containment:* Rotate Supabase `service_role` key immediately in Supabase Dashboard; audit backend/frontend bundles (note: `backend/` API never configures or uses `service_role`).
   - *Investigation & Recovery:* Review Postgres connection logs (`pg_stat_activity` / Supabase logs) for non-`prahari_api` role queries; verify `audit_log` integrity (`verify_audit_chain`); conduct post-mortem.
3. **Suspected Cross-Tenant Data Leakage:**
   - *Detection:* User report, unexpected `http_404` / `authorization_denied` anomaly, or trace RRN complaint anomaly.
   - *Containment:* Pause affected endpoint / revoke implicated operator sessions (`POST /v1/admin/users/{id}:revoke-sessions`); confirm `FORCE ROW LEVEL SECURITY` active on all tenant tables.
   - *Investigation & Recovery:* Verify `tenant_tx()` transaction scoping, inspect `audit_log` for foreign `entity_id` touches, confirm `aad=tenant_id` prevented cross-tenant decryption; notify affected institution owners per contractual & DPDP Act 2023 breach timelines if non-synthetic data were ever involved.
4. **Compromised Administrator or Privileged Officer:**
   - *Detection:* `mfa_aal2_required` anomalies, off-hours `POST /v1/admin/memberships`, or `POST /v1/admin/policies/{ver}:activate`.
   - *Containment:* Call `POST /v1/admin/users/{user_id}:revoke-sessions` (`ADMIN_USERS` + `aal2`) and set `memberships.active = false`; reset Supabase Auth credentials & MFA factors.
   - *Investigation & Recovery:* Audit all policy approvals, role changes, hold approvals, and API clients minted by the compromised `user_id`; roll back unverified policy changes.
5. **Malicious Uploaded Evidence (`evidence_malware_rejected`):**
   - *Detection:* `FailClosedMalwareScanner` (`EICAR` / ClamAV verdict `INFECTED`) or magic-byte active-content block (`ValidationError`).
   - *Containment:* Confirm `quarantine_status = REJECTED`, confirm quarantine blob deleted via `delete_quarantined()`, and verify `/v1/evidence/{id}/download` returns `409 Conflict`.
   - *Investigation & Recovery:* Inspect all recent uploads by `uploaded_by` across the case/tenant; review `sha256_hex` and `audit_log` provenance.
6. **AI Prompt-Injection Incident (`SEC-010`):**
   - *Detection:* Spike in `injection_attempts_detected`, `blocked_actions_attempted`, or `validation_passed=False` fail-closed blocks in `GroundedInvestigatorAgent`.
   - *Containment:* Confirm grounding validator suppressed hallucinated/unvalidated narrative and `requires_human_review=True` prevented auto-execution.
   - *Investigation & Recovery:* Quarantine offending case notes / RAG document chunks (`detect_suspicious_instruction`), update regex/normalization patterns in `ai/investigator/safety.py`, and retain human sign-off.
7. **Audit-Log Integrity Concern:**
   - *Detection:* `prahari verify-audit` / `GET /v1/audit:verify` reports `ok=False`, `broken_at_seq`, or `forbid_mutation()` trigger alerts.
   - *Containment:* Freeze administrative DB mutations and snapshot current `audit_log` + WAL backups immediately (preserving forensic chain of custody).
   - *Investigation & Recovery:* Determine whether DB superuser credentials were misused (recall a DB-internal hash chain protects against application bugs, not a compromised DB superuser with rewrite access); restore verified immutable backup; rotate DB role passwords.
8. **Vulnerable Dependency Disclosure (`pip-audit` / `npm audit`):**
   - *Detection:* CI dependency scan (`poe sec`, `npm audit`) or GitHub Dependabot alert.
   - *Containment:* Assess exploitability (runtime path vs build/dev-only); apply non-breaking patch or block affected feature path if actively exploitable.
   - *Investigation & Recovery:* Upgrade dependency, regenerate [docs/sbom.cdx.json](file:///d:/work/prahari-Guard/docs/sbom.cdx.json), and run full test suite (`poe check`, `npm run check`, `ai pytest`).
9. **Database Outage or Corruption:**
   - *Detection:* `/health/ready` failure, asyncpg connection errors, or Postgres WAL/disk alert.
   - *Containment:* Shed write load cleanly (503 fail-closed on scoring/admin endpoints; degraded fallback scoring policy only if explicitly configured).
   - *Investigation & Recovery:* Restore latest encrypted PITR snapshot per RPO/RTO targets, re-verify `audit_log` chain, and execute smoke checks before restoring traffic.

## 3. Backup, Recovery & Restoration Testing Status (Section 19.4)

- **Target Policy (Deployment Blueprint — `docs/runbooks/restore.md`):** Automated daily encrypted backups + Point-in-Time Recovery (PITR) on managed Supabase Postgres in Mumbai region; restricted solely to infrastructure administrators; target RPO <= 5 minutes (PITR) / 24h (snapshot) and RTO <= 60 minutes.
- **Verification Status:** **`NOT_RUN_ENV`** — No database backup restoration drill could be executed during this assessment because Docker Desktop / local Postgres is stopped on the host and no production Supabase instance is deployed. Do **not** claim verified backup restoration until a full restore drill passes against staging.
