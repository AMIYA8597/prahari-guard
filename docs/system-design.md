# Prahari Backend — System Design Specification (v1.0)

## S1. Requirements

### S1.1 Functional requirements

| ID | Requirement |
| --- | --- |
| FR-01 | Ingest customers, accounts (with declared profiles), liquidity events (FD/RD premature closure, loan top-up), transactions (both legs, single and batch), session signals and risk feeds from bank systems. |
| FR-02 | Score an outgoing payment **before debit** and return a decision (action + obligations + reasons + customer message) synchronously. |
| FR-03 | Run a payment-intervention lifecycle: delay with customer cancellation, trusted-person confirmation with expiry, review holds, kill switch, payee whitelisting with cooling period, final outcome callback. |
| FR-04 | Maintain online features per payer and per payee with sliding windows, distinct counts and running statistics. |
| FR-05 | Evaluate a versioned, tenant-specific policy (rules DSL) with shadow mode and replay simulation. |
| FR-06 | Monitor inbound credits for mule behaviour; compute baseline mule scores; raise deduplicated alerts; group alerts into cases. |
| FR-07 | Implement the SOP hold lifecycle with maker-checker approval, notices in English, Hindi and Bengali, explanation intake, decisions, LEA instructions, auto-release, NCRP and STR obligations, MIS and compliance-breach reporting. |
| FR-08 | Accept victim complaints, run a golden-hour trace across consortium banks with selectable taint strategy, and produce ranked hold recommendations. |
| FR-09 | Operate a consortium hub: keyed-hash identifiers, risk signals (including "released as genuine"), batch lookup, cluster detection. |
| FR-10 | Serve evidence bundles with stable evidence IDs and store AI drafts that cite them; reject drafts citing unknown evidence; require human approval. |
| FR-11 | Export STR-ready drafts and NCRP-ready reports (structured JSON; not official filing formats). |
| FR-12 | Keep a tamper-evident, hash-chained audit log per tenant with a verification command. |
| FR-13 | Manage tenants, users' roles, API clients, policies, model registry and risk feeds through admin APIs. |
| FR-14 | Provide deterministic demo scenarios (`digital_arrest`, `mule_ring`, `kirana_fp_guard`) and a replay CLI for load testing. |

### S1.2 Non-functional requirements

| ID | Requirement | Target |
| --- | --- | --- |
| NFR-01 | Scoring latency (server-side, excluding network) | p95 < 100 ms, p99 < 150 ms on the hosted free tier; p95 < 30 ms locally with in-memory features |
| NFR-02 | Scoring throughput | ≥ 50 req/s on one local container; hosted demo ≈ 5–20 req/s (free-tier limits) |
| NFR-03 | Durability | A decision is committed to Postgres before the response is sent (configurable, default `sync`) |
| NFR-04 | Availability posture | Graceful degradation when Redis or a model is unavailable (S6); no single dependency failure returns 5xx for scoring |
| NFR-05 | Correctness of SOP timelines | Zero missed deadlines in the automated test suite; late sweeper runs apply transitions with the correct effective time and record a breach |
| NFR-06 | Isolation | Tenant isolation enforced in application code **and** Postgres RLS; tested |
| NFR-07 | Auditability | Every decision reproducible from the stored feature snapshot, policy hash and model version |
| NFR-08 | Privacy | PII encrypted at rest, blind-indexed, never logged; synthetic data only |
| NFR-09 | Cost | ₹0 infrastructure: Supabase free, Upstash free, Render/HF free, GitHub Actions |
| NFR-10 | Maintainability | Hexagonal modules, mypy strict, ≥ 85% coverage, ADRs for decisions |
| NFR-11 | Data residency | Use the Supabase Mumbai region, matching RBI's requirement that payment-system data be stored in India |

## S2. Capacity estimates and targets

These are interview-grade back-of-envelope numbers; the demo runs far smaller.

- **National scale.** UPI processed about 824 million transactions a day in November 2026 — about **9,500 per second on average**; peaks are several times higher.
- **One large bank as remitter** (illustrative assumption: 20% of national debits): ≈ 1,900 TPS average, design peak ≈ 6,000 TPS.
- **Decision record size** ≈ 1.5 KB with feature snapshot → 1,900 × 86,400 × 1.5 KB ≈ **246 GB/day**. Implication: monthly partitions, hot window in Postgres (days), cold storage in object storage as Parquet, analytics in a columnar store.
- **Online feature reads per decision:** one Redis round trip (Lua script for streaming counters), run concurrently with one Postgres reference-signal read.
- **Demo scale (free tier):** 5 synthetic banks, ~50,000 accounts, ~1–2 million transactions kept *outside* Supabase as Parquet (Layer 2); only demo slices (≤ 200k rows) are loaded into the free database to stay within its size cap.

## S3. Architecture

### S3.1 Style

**Modular monolith with hexagonal (ports-and-adapters) modules**, deployed as one container image that can run in two modes:

- `api` mode: FastAPI app; also runs an in-process background worker while awake.
- `worker` mode: the same codebase running only the queue worker (used locally and in production; on the free tier the API process does both).

Rationale (ADR-0001): one deployable keeps the free tier viable and makes transactions across modules simple; module boundaries and ports keep a later split into services (scoring service, case service, hub) mechanical.

### S3.2 Logical components

```
                 ┌──────────────────────── Bank systems (simulated) ─────────────────────────┐
                 │  payment orchestrator · core banking feed · PSP app backend · complaints │
                 └───────────────┬──────────────────────────┬──────────────────────────────────┘
                     HMAC-signed │ REST                     │ webhooks (signed)
┌────────────────────────────────▼──────────────────────────┴────────────────────────────────────┐
│ API layer (FastAPI)  auth · rate limit · idempotency · validation · problem+json · metrics      │
├──────────────┬───────────────┬────────────────┬───────────────┬───────────────┬────────────────┤
│ Ingestion    │ Decisioning   │ Cases & Alerts │ SOP Holds     │ Trace & Graph │ Consortium Hub │
│              │ features →    │                │ state machine │ taint engine  │ HMAC ids,      │
│              │ models →      │                │ deadlines     │ recommendations│ signals,      │
│              │ policy        │                │ notices       │               │ clusters       │
├──────────────┴───────────────┴────────────────┴───────────────┴───────────────┴────────────────┤
│ Investigator backend (evidence bundles, drafts, approvals) · Reporting (MIS, STR, NCRP) · Audit │
├─────────────────────────────────────────────────────────────────────────────────────────────────┤
│ Ports: Repositories · FeatureStore · PayerRiskModel · MuleRiskModel · Notifier · Clock · Queue  │
├─────────────────────────────────────────────────────────────────────────────────────────────────┤
│ Adapters: Postgres (SQLAlchemy Core/asyncpg) · Redis/Memory/Postgres feature stores ·          │
│ baseline models (YAML) · simulated notifier · signed webhook sender                             │
└───────────────┬───────────────────────────────┬───────────────────────────────┬────────────────┘
                │                               │                               │
        Supabase Postgres                 Redis (Upstash)               Supabase Storage
  schema `prahari`, RLS, partitions,     online features,               (Layer 2: model
  pg_cron, pg_net, Vault, jobs/outbox    rate-limit buckets             artifacts only)
```

### S3.3 Deployment topology

**Local development (Windows 11):** `supabase start` (Docker) provides Postgres on `127.0.0.1:54322`, Auth/API gateway on `54321`, Studio on `54323`. `docker compose up -d redis` provides Redis on `6379`. The API runs with `uv run poe dev` on `http://127.0.0.1:8000`. pg_net reaches the host API at `http://host.docker.internal:8000`.

**Hosted demo (free):**
- API container on Render (or Hugging Face Spaces), region as close to Mumbai as the free plan allows.
- Supabase project in Mumbai; the API connects through the **Supavisor pooler in session mode** (IPv4-compatible) as the dedicated role `prahari_api` (username format `prahari_api.<project_ref>`). If transaction mode (port 6543) is ever used, asyncpg's statement cache must be disabled (`statement_cache_size=0`) because prepared statements do not survive transaction pooling.
- Upstash Redis in Mumbai (TLS `rediss://`).
- GitHub Actions: CI on every PR; `ticker.yml` every 5 minutes; `keepalive.yml` every 3 days.

**Production target (for interviews; S15):** separate scoring service pods, Kafka/Redpanda event backbone, Redis Cluster, Postgres with read replicas and partition archiving, object storage + columnar analytics, KMS/HSM for keys, mTLS between services.

### S3.4 Living with free-tier constraints (design decisions)

| Constraint | Design response |
| --- | --- |
| No always-on free background worker; free web services sleep when idle | Business deadlines are **data**, not timers: each hold/payment row stores `next_deadline_at`. A sweeper applies every overdue transition idempotently, using the deadline time as the effective time. Triggers: (1) in-process worker loop while the API is awake; (2) `pg_cron` every minute calls `prahari.ping_api_tick()`, which uses `pg_net` to POST a signed request to `/internal/jobs/tick` (waking the API); (3) GitHub Actions cron every 15 minutes as backup. Late processing is recorded as `sweeper_lag_seconds` and, where an SOP SLA was crossed, as a breach. |
| Supabase free projects pause when idle | `keepalive.yml` calls `/health/ready` (which runs a DB query) every 3 days. |
| Small database size cap | Monthly partitions; the `prahari archive` CLI reports which non-audit records are past retention (dry-run only; it exports and drops nothing); large simulations live outside the DB. STR/NCRP exports are streamed in the HTTP response, not stored. |
| Upstash monthly command cap | One Lua script per scoring call; local benchmarks run against local Redis; feature store can fall back to Postgres. |
| Cold starts (30–60 s) | Health endpoint warms connections; scoring latency is measured server-side and reported separately from network time. |

## S4. Module responsibilities

| Module | Owns | Key ports | Notes |
| --- | --- | --- | --- |
| `core` | clock, ids, money, errors, logging, crypto (AES-GCM, blind index), pagination, IST time utilities | — | No business logic |
| `domain.payments` | payment intervention state machine, actions, obligations | — | Pure |
| `domain.policy` | rules DSL schema, evaluator, action precedence, policy hashing | — | Pure; no `eval` |
| `domain.features` | feature definitions, feature schema version, Welford, window maths | — | Shared later with Layer 2 (single source of truth → no training/serving skew) |
| `domain.scoring` | `PayerRiskModel`, `MuleRiskModel` protocols; baseline logistic-of-weighted-sum models | `ModelRegistry` | Baselines read weights from YAML |
| `domain.holds` | SOP state machine, deadline calculator, SOP config model | — | Pure; exhaustive tests |
| `domain.cases` | alert dedupe keys, case state machine, priority/SLA rules | — | Pure |
| `domain.trace` | event-driven taint engine (HAIRCUT, FIFO, LIFO), ranking | — | Pure; property tests |
| `domain.consortium` | identifier normalisation, keyed hashing, union-find clustering | — | Pure |
| `domain.audit` | canonical JSON, hash-chain computation and verification | — | Pure |
| `application.*` | one use case per module (e.g. `score_payment`, `propose_hold`, `run_trace`) | all ports | Transaction boundaries live here |
| `adapters.db` | engine, `tenant_tx`, `network_tx`, table definitions, repositories | implements repository ports | SQLAlchemy Core |
| `adapters.features` | memory, Redis (Lua), Postgres feature stores | `FeatureStore` | Differential-tested against each other |
| `adapters.models` | baseline model loaders; registry reader | `ModelRegistry` | ONNX runner added in Layer 2 |
| `adapters.notify` | simulated channels (persist + in-app inbox), signed webhooks | `Notifier` | No paid SMS |
| `adapters.storage` | — | — | Added in Layer 2 for model artifacts; Layer 1 does not use Supabase Storage |
| `api` | routers, DTOs, auth dependencies, middleware, error mapping | application | Thin |
| `workers` | queue runner, outbox relay, handlers, sweeper, tick endpoint logic | application | Idempotent handlers |
| `cli` | seed, scenarios, replay, API-client creation, audit verification, partition maintenance | application | Typer |

## S5. Key flows

### F1 — Score a payment (critical path, target p95 < 100 ms)

1. Bank orchestrator sends `POST /v1/payments/score` with HMAC signature, `Idempotency-Key` = `txn_ref`.
2. Middleware: request id, body-size limit, signature + timestamp + nonce verification, rate limit.
3. Idempotency: if a decision with this `(tenant_id, txn_ref)` exists → same payload hash returns the stored response (`200`, header `Idempotent-Replayed: true`); different payload → `409 idempotency_conflict`.
4. Normalise payee identifiers → blind index (bank-local) and consortium `net_id` (keyed hash).
5. Feature read, two concurrent calls: **one** Redis Lua call returns the streaming counters (payer velocity windows, new payees in 7d, Welford stats), and **one** Postgres reference read (`PostgresFeatureStore.read_reference_signals`, budget `FEATURE_STORE_REFERENCE_TIMEOUT_MS`) returns the system-of-record signals: liquidity event in 72h, 30-day daily-outflow median, payee edge history (first-time flag, count, total; the larger of the Redis and Postgres counts wins), whitelist state, local mule score, consortium level, mobile-risk level and revocation, and payee account age, type and merchant flag. If the reference read fails or times out, the snapshot is marked `degraded=true`. **One** more DB read (cached in-process for 30 s) returns customer controls (kill switch, trusted contact, birth year, PwD flag, language).
6. Payer model (baseline or champion) → score + top contributing reasons. Payee score = max(local mule score, consortium-derived score) with reasons.
7. Policy evaluation → action, obligations, delay seconds, reason codes, customer message template.
8. Single DB transaction: insert `payment_decisions` row (state per action), insert `outbox` event `payment.decided`, append audit entry. `payee_edges` (payment count, total, last paid) is upserted later, inside the transaction of the transition to `EXECUTED`, so it counts only executed payments.
9. Update online counters for the attempt (async, fire-and-forget with error metric; counters for completed payments are updated on the outcome callback).
10. Return response with `Server-Timing` header (`feat`, `model`, `policy`, `db`, `total`).
11. Shadow models (if registered) score off the critical path in a job and write `shadow_scores`.

### F2 — Delay (one-hour lag) lifecycle

`DELAYED` decision stores `release_at`. Customer may `POST /v1/payments/{id}/cancel` before `release_at` → `CANCELLED`. The sweeper moves due rows to `APPROVED` (or to `AWAITING_TRUSTED_CONFIRMATION` if that obligation is still pending) and emits `payment.released` (bank orchestrator receives a signed webhook to execute).

### F3 — Trusted-person confirmation

Eligible when the customer is 70+ or PwD, amount > threshold, and an active trusted contact whose `effective_from` (set time + 24 h cooling) has passed exists. Decision enters `AWAITING_TRUSTED_CONFIRMATION` with `confirm_expires_at` (default 30 min). Bank app backend posts the trusted person's confirm/reject → `APPROVED` (then `DELAYED` if a lag obligation also applies) or `DECLINED`; expiry → `EXPIRED`. If the customer is eligible but has no effective trusted contact, policy falls back to `DELAY` + `WARN` and records reason `TRUSTED_CONTACT_UNAVAILABLE`.

### F4 — Credit ingestion → mule features → alert

Credit legs arrive via `POST /v1/transactions` (or batch). In the same transaction: insert transaction, update account balance snapshot, enqueue `mule.features.update` job (deduped per account per minute). The job updates mule features (FIFO dwell matching, pass-through ratio, distinct payers, bank diversity, declared-profile ratio), scores with the mule model, upserts `mule_scores`, refreshes the feature-store cache, and raises a deduplicated `PAYEE_MULE_RISK` alert when the score crosses the tenant threshold. Credits ≥ ₹1,000 into an account above the "propose hold" threshold create a **hold proposal** (never an automatic hold) for analyst review.

### F5 — SOP hold lifecycle

Propose (analyst/system) → approve (nodal officer; account-level needs a second distinct approver with compliance role and justification) → `ACTIVE_AWAITING_EXPLANATION` with deadlines computed → notice queued (SLA immediate or end of next day IST) → explanation intake → `UNDER_REVIEW` → decision (`REMOVE` / `CONTINUE_AND_REPORT` / `COMPLY_LEA`) → decision notice → if continued: NCRP report recorded, wait for LEA instruction until day 30 after the reference date → auto-release on day 31, capped at 60 days from hold date → terminal. Every step writes `hold_events` + audit. Full spec in S8.2.

### F6 — Complaint → golden-hour trace → holds

Victim's bank posts a complaint with the RRNs of the scam payments. A `trace.run` job runs in **network scope** (simulated DPIP/NCRP view), follows money across consortium banks via RRN-linked legs, allocates taint by the selected strategy, estimates recoverable amounts from balances, and writes ranked `trace_recommendations` scoped to each holding bank's tenant. Each bank's analyst accepts a recommendation → creates a hold proposal pre-filled with amount and evidence.

### F7 — Consortium signal sharing

When a case closes as confirmed mule (or a hold is released as genuine), an outbox event triggers `consortium.share` → hub ingests signal for each identifier `net_id` → recomputes identifier risk and cluster membership (union-find job) → all banks' feature caches pick up the change on next refresh. "Released as genuine" lowers risk so innocent account holders are not blacklisted forever.

Aggregation keeps only the **latest signal per contributing bank** for each identifier, so a bank that later releases a hold as genuine supersedes its own earlier `MULE_CONFIRMED` and one bank cannot inflate a score by repeating itself. `consortium.aggregate` jobs coalesce: a job created before the last recompute started is skipped, because that recompute already saw its signal.

### F8 — Tick and sweepers

`/internal/jobs/tick` (signed) or the in-process loop: reclaim expired leases → relay outbox → run due jobs (bounded batch) → run sweepers: payment delays/expiries, hold deadlines, notice SLAs, retention purge. Each sweeper processes rows `WHERE next_deadline_at <= now()` in batches with `FOR UPDATE SKIP LOCKED`.

Failure isolation and fairness:
- Each maintenance step runs guarded: one failing sweeper is logged and the tick still processes jobs.
- Inside the payment and hold sweepers, each tenant runs in its own transaction and each row in its own **savepoint**. A row that raises is rolled back alone and logged (`payment_sweep_row_failed`, `hold_sweep_row_failed`); a tenant that fails is skipped without stopping the others.
- The hold budget per tick is shared fairly (each tenant gets at most `ceil(limit / tenants)`), and payments are capped at 500 per tenant per tick, oldest deadline first. Neither a backlog nor a poisoned row can starve other tenants.
- Retention purge (`RETENTION_*` settings) runs at most once per interval, deleting in batches: finished jobs, published outbox rows, old nonces, expired revoked tokens and expired idempotency keys.
- `UNDER_REVIEW` payments whose review SLA passes expire on the sweep; jobs are claimed one at a time so each lease starts when its job starts.
- `POST /v1/audit:verify` is bounded: it verifies at most `limit` entries (≤ 20,000) from `from_seq`, anchored on the stored hash of entry `from_seq - 1`, hashes off the event loop, and returns `next_from_seq` until the chain end.

### F9 — Investigator draft approval (Layer 2 integration)

Layer 2 agent (machine client with `investigator:read_evidence`, `investigator:write_draft`) fetches `/evidence-bundle`, writes a draft whose every claim lists evidence IDs. The backend validates that all cited IDs exist in that case's bundle (else `422 unknown_evidence`), stores the draft as `DRAFT`. A human with `investigator:review_draft` approves or rejects. Approved notice drafts can be sent; approved STR drafts populate `str_reports`. The agent can never place, approve or release a hold.

## S6. Consistency, concurrency and failure modes

| Situation | Behaviour |
| --- | --- |
| Duplicate scoring request (same `txn_ref`) | Unique `(tenant_id, txn_ref)` on `payment_decision_refs`; replay returns stored response; different payload → 409 |
| Two analysts decide the same hold | Optimistic locking: `UPDATE … WHERE id=$1 AND version=$2`; loser gets `409 conflict` |
| Worker crash mid-job | Lease expires (`locked_until`), job reclaimed; handlers are idempotent (dedupe keys, upserts, state guards) |
| Outbox relay crash | Events remain unpublished; relay retries; consumers dedupe on `event_id` |
| Redis unavailable or > 25 ms timeout | Scoring enters **degraded mode**: use Postgres fallback for critical features (payee edge, kill switch) within a 40 ms budget; if still unavailable, apply policy `degraded` block (default: allow below ₹10,000 with `DEGRADED_MODE` reason, hold-for-review at or above) and mark `degraded=true` |
| Model error | Fall back to the previous champion, then to the baseline; never return 5xx from scoring for model failures |
| ONNX model misconfigured in prod | With `PAYER_MODEL_PROVIDER=onnx` the model is loaded and sha256-verified in the app lifespan. Under `ENV=prod` a missing package, unapproved manifest or checksum mismatch raises and **the API does not start**: an operator sees it immediately instead of a silent switch to the YAML baseline. Non-prod falls back with a logged reason |
| DB unavailable on scoring | Return `503` with `Retry-After`; the bank orchestrator's documented contract is fail-safe (Layer 3/4 docs); never return a decision that was not persisted when `DECISION_PERSIST_MODE=sync` |
| Sweeper runs late (API asleep) | Transitions applied with `effective_at = deadline`; `sweeper_lag_seconds` recorded; SOP SLA breaches recorded in `sop_breaches` |
| Clock skew on signed requests | ±300 s window; nonce cache 10 min |
| Partition missing for incoming month | the worker calls `prahari.ensure_monthly_partitions` on its first tick and then at most every 6 hours (pg_cron also runs it where available); insert into a missing partition fails loudly (no default partition) and raises an alert metric |
| Policy activated with a bug | Maker-checker activation; `POST /v1/admin/policies/{version}:simulate` replay required before activation (stored evidence of simulation); instant rollback = re-activate previous version |
| Audit chain contention | Per-tenant advisory transaction lock while appending; chain verification job alerts on any break |

## S15. Production scale-out path (interview narrative)

| Concern | Free-tier demo | At bank / national scale |
| --- | --- | --- |
| Ingestion | REST + Postgres outbox | Kafka/Redpanda topics per event type; exactly-once processing via idempotent consumers |
| Online features | Redis + Lua | Redis Cluster or Aerospike; streaming feature computation (Flink); feature registry (e.g. Feast) shared with training |
| Models | YAML baselines → ONNX in-process | Dedicated scoring service; ONNX Runtime/Triton; champion–challenger with traffic splitting |
| Graph | SQL + Python taint engine | Incremental graph store (Memgraph/Neo4j/TigerGraph or in-house adjacency in Redis); streaming community detection |
| Database | One Postgres, monthly partitions | Postgres per bounded context, read replicas, partition archiving to object storage; Citus/Aurora for scale; ClickHouse for analytics and MIS |
| Scheduling | Deadlines as data + sweepers | Same pattern on a durable scheduler (Temporal or Kafka-based delay queues) |
| Consortium | Keyed HMAC, one hub table | OPRF/PSI-based matching, hub as a separate legal entity (DPIP-style), signed signal feeds |
| Security | App-level AES keys in env | KMS/HSM, envelope encryption, mTLS service mesh, SIEM integration, ISO 27001-style controls |
| Availability | Single region, sleep-tolerant | Multi-AZ active-active in Indian regions (data localisation), tenant pinning, chaos testing |
| Latency | p95 < 100 ms server-side | p99 < 50 ms with co-located feature store and model, async persistence via durable log |

## Architecture & Flow Diagrams

### 1. High-Level Component Architecture

```mermaid
flowchart LR
    BankOrch["Bank Payment Orchestrator / PSP"] -->|"HTTPS + HMAC-SHA256 / JWT"| API["FastAPI Modular Monolith"]
    AnalystUI["Analyst / Hub / Investigator Clients"] -->|"Supabase Auth JWT + RBAC"| API
    API --> FastPath["Scoring & Policy Service (p95 < 100ms budget)"]
    API --> SlowPath["Cases, SOP Holds, Trace & Consortium Services"]
    API --> InvBoundary["Investigator Boundary (Evidence-Grounded Drafts)"]
    FastPath --> FeatPort["ResilientFeatureStore"]
    FeatPort --> Redis[("Redis + Lua")]
    FeatPort -.->|"Timeout / Fallback"| PG[("Supabase Postgres + RLS")]
    SlowPath --> PG
    InvBoundary --> PG
    PG -->|"Outbox + FOR UPDATE SKIP LOCKED"| Worker["Async Worker & Deadline Sweepers"]
    Worker -->|"SSRF-Guarded HMAC Webhooks"| BankOrch
```

### 2. Container & Deployment Architecture

```mermaid
flowchart TB
    subgraph Cloud["Hosted Free-Tier Deployment"]
        API["Render / HF Spaces Container (non-root Docker, Uvicorn + In-Process Worker)"]
        Supa[("Supabase Postgres (Mumbai, Supavisor Pooler, RLS + pg_cron/pg_net)")]
        Upstash[("Upstash Redis (TLS Feature Store + Rate Limit)")]
        GHA["GitHub Actions Ticker / CI (.github/workflows/)"]
    end
    API -->|"prahari_api role"| Supa
    API --> Upstash
    GHA -->|"Signed /internal/jobs/tick"| API
    Supa -->|"pg_net ping_api_tick()"| API
```

### 3. Transaction Scoring Sequence (`F1`)

```mermaid
sequenceDiagram
    participant P as Bank Orchestrator
    participant A as Auth + Idempotency Middleware
    participant F as ResilientFeatureStore
    participant M as Baseline/ONNX Models + Policy DSL
    participant D as Postgres (tenant_tx)
    P->>A: POST /v1/payments/score (HMAC + Idempotency-Key)
    A->>F: Fetch Welford, velocity & payee consortium risk (25ms budget)
    alt Redis timeout or unavailable
        F-->>A: Postgres fallback / degraded=true
    end
    A->>M: Score payer & payee + evaluate YAML Policy DSL
    M-->>D: Persist payment_decisions + feature_snapshot + audit_log + outbox
    D-->>P: 200 Decision (ALLOW | WARN | DELAY | TRUSTED_CONFIRM | HOLD_FOR_REVIEW | DECLINE)
```

### 4. Complaint-to-Case Workflow (`F6`)

```mermaid
flowchart LR
    Comp["POST /v1/complaints"] -->|"Atomic complaint + trace + outbox"| Outbox["complaint.received"]
    Outbox -->|"Worker: trace.run"| Trace["Cross-Bank Golden-Hour Tracer (network_tx)"]
    Trace -->|"Tenant-partitioned rows"| Recs["trace_recommendations (per receiving bank)"]
    Recs -->|"POST :accept (traces:act)"| PropHold["PROPOSED SOP Hold (capped by live balance)"]
    Cases["Alert / Case Lifecycle"] --> Inv["Investigator Bundle & Human-Approved Drafts"]
    PropHold --> Cases
```

### 5. Hold Lifecycle State Machine (`S8.2`)

```mermaid
stateDiagram-v2
    [*] --> PROPOSED: Propose AMOUNT or ACCOUNT Hold
    PROPOSED --> ACTIVE_AWAITING_EXPLANATION: Approve (AMOUNT)
    PROPOSED --> PENDING_SECOND_APPROVAL: 1st Approve (ACCOUNT)
    PROPOSED --> REJECTED_PROPOSAL: Reject
    PENDING_SECOND_APPROVAL --> ACTIVE_AWAITING_EXPLANATION: 2nd Distinct Compliance Approve
    PENDING_SECOND_APPROVAL --> REJECTED_PROPOSAL: Reject
    ACTIVE_AWAITING_EXPLANATION --> UNDER_REVIEW: Explanation Recorded OR Day-20 Sweeper
    UNDER_REVIEW --> CONTINUED_REPORTED: CONTINUE_AND_REPORT
    UNDER_REVIEW --> RELEASED: REMOVE
    UNDER_REVIEW --> LEA_DIRECTED: COMPLY_LEA
    CONTINUED_REPORTED --> AUTO_RELEASED: Day-31 / Day-60 Cap Sweeper
    CONTINUED_REPORTED --> RELEASED: Manual / LEA Release
    LEA_DIRECTED --> RELEASED: LEA Release Instruction
```

### 6. Golden-Hour Money-Trail Sequence (`S9.11`)

```mermaid
sequenceDiagram
    participant C as Bank A Complaint API
    participant W as Worker (trace.run)
    participant N as Postgres (network_tx)
    participant T as Receiving Banks (PRBB, PRBC)
    C->>N: Insert complaint + QUEUED trace + outbox
    W->>N: Load seed credits & chronological debits (72h window, max 6 hops)
    W->>W: Priority-queue taint propagation (HAIRCUT | FIFO | LIFO)
    W->>N: Persist trace summary + tenant-scoped trace_recommendations (>= ₹1,000)
    T->>N: GET /v1/traces/{id}/recommendations (tenant_tx -> sees only own rows)
```

### 7. Background Job Processing (`S9.14`)

```mermaid
flowchart LR
    Tick["POST /internal/jobs/tick or Worker Loop"] --> Reclaim["Reclaim Expired Leases"]
    Reclaim --> Relay["Relay Unpublished Outbox -> jobs"]
    Relay --> Sweep["Run Due Sweepers (payment delays, hold deadlines, STR checks)"]
    Sweep --> Claim["SELECT ... FOR UPDATE SKIP LOCKED (batch)"]
    Claim --> Exec["Execute Idempotent Handler"]
    Exec -->|"Success"| Done["Mark SUCCEEDED"]
    Exec -->|"Transient Error"| Retry["Backoff Retry / Mark DEAD past max_attempts"]
```

### 8. Authentication & Authorisation Flow

```mermaid
sequenceDiagram
    participant C as Caller
    participant Auth as api/security.py
    participant DB as Security Definer RPC / AuthRepo
    C->>Auth: Bearer JWT (User) OR Bearer prk_ API key + HMAC Signature (Machine)
    alt JWT User
        Auth->>Auth: Verify JWKS RS256/ES256 or HS256 (iss, aud, exp, nbf)
        Auth->>DB: memberships_for_user(user_id) RPC (never user_metadata)
    else API Client
        Auth->>Auth: Check +-300s skew, constant-time HMAC(secret), record nonce
        Auth->>DB: Verify API key hash + tenant & scopes
    end
    Auth->>Auth: Enforce Permission matrix -> 401 / 403 / proceed inside tenant_tx
```

### 9. Multi-Bank Data Isolation & Consortium Boundary

```mermaid
flowchart TB
    BankA["Bank A (PRBA)"] -->|"tenant_tx(app.tenant_id=PRBA)"| RLS["FORCE ROW LEVEL SECURITY"]
    BankB["Bank B (PRBB)"] -->|"tenant_tx(app.tenant_id=PRBB)"| RLS
    RLS -->|"Cross-tenant query"| FourOhFour["0 rows -> HTTP 404 NotFound"]
    BankA -->|"POST /v1/consortium/signals (net_id only)"| Hub["Consortium Hub (consortium_tx)"]
    BankB -->|"POST /v1/consortium/lookup (<=500 hashes)"| Definer["SECURITY DEFINER consortium_lookup()"]
    Definer --> Hub
```

### 10. Database Entity Relationship Overview

```mermaid
erDiagram
    TENANTS ||--o{ CUSTOMERS : owns
    TENANTS ||--o{ ACCOUNTS : owns
    CUSTOMERS ||--o{ ACCOUNTS : holds
    ACCOUNTS ||--o{ TRANSACTIONS : records
    TRANSACTIONS ||--o| PAYMENT_DECISIONS : evaluated_by
    TENANTS ||--o{ ALERTS : raises
    ALERTS }o--o| CASES : grouped_into
    CASES ||--o{ HOLDS : tracks
    HOLDS ||--o{ HOLD_EVENTS : appends
    HOLDS ||--o{ NOTICES : generates
    COMPLAINTS ||--|| TRACES : triggers
    TRACES ||--o{ TRACE_RECOMMENDATIONS : emits
    CASES ||--o{ AI_DRAFTS : drafts
    CASES ||--o{ STR_REPORTS : files
```

### 11. Transactional Outbox Flow (`S9.15`)

```mermaid
sequenceDiagram
    participant Svc as Application Service
    participant DB as Postgres Transaction
    participant Relay as Outbox Relay Worker
    participant Handler as Domain Job Handler
    Svc->>DB: BEGIN (tenant_tx)
    Svc->>DB: Write domain row + audit_log + INSERT outbox(published_at=NULL)
    Svc->>DB: COMMIT (atomic durability)
    Relay->>DB: Claim unpublished outbox rows -> INSERT jobs -> SET published_at=now()
    Handler->>DB: Claim job via FOR UPDATE SKIP LOCKED -> Execute idempotently
```

### 12. Failure & Recovery Flow

```mermaid
flowchart TD
    Fail["Dependency Failure / Worker Crash / Late Cron"] --> Branch{"Which Sub-system?"}
    Branch -->|"Redis Timeout (>25ms)"| Deg["Postgres Critical Read -> Degraded Policy Mode (ALLOW < ₹10k / HOLD >= ₹10k)"]
    Branch -->|"Worker Crash"| Lease["Lease Expires -> Reclaimed on Next Tick -> Idempotent Re-run"]
    Branch -->|"Late Sweeper / Sleep"| SLA["Stamp effective_at = deadline -> Log sop_breaches lag"]
    Branch -->|"Model Error / Timeout"| ModFB["Fall back to Champion / Baseline YAML -> Never 5xx scoring"]
```
