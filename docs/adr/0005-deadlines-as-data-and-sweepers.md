# ADR-0005: Deadlines as Data and Idempotent Sweepers for Free-Tier Scheduling

- **Status:** Accepted
- **Date:** 2026-12-04
- **Deciders:** Amiya Chowdhury

## Context

RBI's draft SOP and APP lag mechanisms enforce strict time-bound transitions: 5-minute digital notice SLAs, 1-hour APP delays, 30-minute trusted-person confirmation expiry, 20-day explanation windows, 10/30-day decision deadlines, day-31 auto-release, and a 60-day maximum hold cap. On free-tier hosting (Render/HF Spaces), web services sleep when idle and always-on worker dynos are unavailable.

## Decision

Represent every business deadline explicitly as **data** (`next_deadline_at`, `next_deadline_kind`, plus individual milestone timestamps) in Postgres rows. Run **idempotent sweepers** that query `WHERE next_deadline_at <= now` with `FOR UPDATE SKIP LOCKED` and apply transitions using `effective_at = deadline` (recording any `sweeper_lag_seconds` and `sop_breaches`). Trigger sweepers via three redundant paths:

1. In-process worker loop while the API container is awake.
2. `pg_cron` every minute calling `pg_net` to POST a signed ping to `/internal/jobs/tick` (waking the API).
3. GitHub Actions cron (`ticker.yml`) every 15 minutes as an external backup.

## Alternatives Considered

- **In-memory timers / `asyncio.sleep`:** Rejected because container restarts or free-tier sleep lose all scheduled timers.
- **Paid cloud scheduler / Temporal Cloud:** Rejected due to ₹0 infrastructure constraint (R28).

## Consequences

- **Positive:** Zero lost deadlines across restarts or sleep periods; deterministic testing with `FrozenClock`/`MutableClock` without sleeping; exact regulatory audit trail distinguishing `effective_at` from `recorded_at`.
- **Negative / Trade-offs:** Actual execution may lag the deadline when the free-tier host wakes from sleep; lag is transparently measured and flagged in `sop_breaches`.
- **Follow-up / Revisit Trigger:** In production (S15), pair the same data model with dedicated always-on worker replicas or Temporal while retaining idempotent sweeper invariants.
