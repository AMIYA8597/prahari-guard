# Runbook: Fraud, Dependency & Compliance Incident Response

1. **Redis Outage / Latency Spike (`degraded=true` decisions):**
   - Scoring automatically enters degraded mode (`system.degraded=true`) without returning 5xx: low-value payments (`< ₹10,000`) allow with `DEGRADED_MODE`, higher values hold for review. Check `prahari_degraded_decisions_total` and restore Redis connectivity.
2. **Missed SOP Deadline / Sweeper Lag:**
   - Late sweeper runs stamp transitions with `effective_at = deadline` and record `DECISION_LATE`, `NOTICE_LATE`, or `HOLD_EXCEEDED_MAX` rows in `prahari.sop_breaches`. Inspect `GET /v1/reports/sop-breaches` and escalate overdue items to the bank's designated `NODAL_OFFICER`.
3. **AI / Model Incident (RBI FREE-AI Alignment):**
   - Immediately roll back policy to the prior version via `POST /v1/admin/policies/{prev_version}:activate` or demote an ONNX challenger back to `baseline_payer@1.0.0` / `baseline_mule@1.0.0`.
4. **Confirmed Security / Audit Break:**
   - Rotate compromised API client keys (`:revoke`), run `prahari verify-audit`, preserve immutable logs, and notify stakeholders per DPDP Rules 2025 timelines.
