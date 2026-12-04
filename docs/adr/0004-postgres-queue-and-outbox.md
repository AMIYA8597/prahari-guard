# ADR-0004: Postgres Job Queue and Transactional Outbox Over an External Broker

- **Status:** Accepted
- **Date:** 2026-12-04
- **Deciders:** Amiya Chowdhury

## Context

PRAHARI must emit events (`payment.decided`, `transaction.ingested`, `hold.state_changed`, `consortium.signal`, etc.) and run asynchronous jobs (mule feature updates, notices, signed webhooks, golden-hour traces, union-find clustering) atomically with database state changes, while running within ₹0 free-tier infrastructure limits.

## Decision

Use a **Postgres transactional outbox** (`prahari.outbox`) and a **Postgres job queue** (`prahari.jobs`) claimed via `UPDATE ... WHERE id IN (SELECT ... FOR UPDATE SKIP LOCKED)` with 60-second leases and exponential-backoff retries.

## Alternatives Considered

- **Kafka / Redpanda + separate consumer cluster:** Rejected because operating a managed or self-hosted broker is outside free-tier budget and introduces dual-write consistency issues without Debezium/CDC.
- **Redis Streams / Celery:** Rejected because Redis (Upstash free tier) has tight monthly command caps and is not durable enough as the primary source of truth for regulated hold notices and audit-linked side effects.

## Consequences

- **Positive:** Exact transactional atomicity between state transitions, audit entries, and outbox rows in a single DB commit; zero extra infrastructure to host or maintain.
- **Negative / Trade-offs:** Polling/tick latency is higher than push brokers and throughput is bounded by Postgres write IOPS (sufficient for demo and moderate bank load).
- **Follow-up / Revisit Trigger:** At high national/bank throughput (S15), migrate outbox relay to Debezium/CDC publishing into Kafka/Redpanda while keeping the same application event contracts.
