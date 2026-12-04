# ADR-0001: Modular Monolith with Hexagonal Architecture

- **Status:** Accepted
- **Date:** 2026-12-04
- **Deciders:** Amiya Chowdhury

## Context

PRAHARI covers real-time payment scoring (< 100 ms p95), mule detection, RBI SOP debit-hold workflows, cross-bank money tracing, a consortium hub, and an investigator backend. We are deploying on free-tier infrastructure (a single FastAPI/Uvicorn container on Render or Hugging Face Spaces, plus one free Supabase Postgres instance) while designing clean boundaries that can evolve into independent services at bank or national scale.

## Decision

Build PRAHARI as a **modular monolith** following **hexagonal (ports-and-adapters) architecture** inside one Python package (`prahari`):

- `domain/`: pure Python business logic (state machines, policy DSL, trace engine, feature math, hash-chain verification) with zero I/O, no FastAPI, and no SQLAlchemy imports.
- `ports/`: `Protocol` definitions for repositories, feature stores, models, notifiers, clocks, and queues.
- `application/`: use-case orchestration and transaction boundaries.
- `adapters/`: concrete Postgres, Redis/memory, baseline YAML model, and simulated notification implementations.
- `api/` and `workers/`: thin HTTP and background-job entrypoints sharing the same codebase and deployable image (`api` mode and `worker` mode).

## Alternatives Considered

- **Microservices from day one:** Rejected because free-tier hosting cannot sustain multiple always-on containers without cross-service cold-start cascades, distributed transaction complexity, and operational overhead.
- **Layered MVC without ports:** Rejected because mixing SQLAlchemy and FastAPI models directly into domain logic prevents pure property testing, creates training/serving skew with Layer 2 ML, and makes future extraction costly.

## Consequences

- **Positive:** Single-process local development, ACID transactions across domain modules (e.g., decision + outbox + audit log in one commit), and fast unit/property testing of `domain/`.
- **Negative / Trade-offs:** Discipline is required to prevent cross-module imports that bypass `ports/` or `application/`.
- **Follow-up / Revisit Trigger:** When scoring QPS or compliance isolation requires independent scaling, `domain.scoring` + `adapters.features` can be extracted behind the existing `FeatureStore` and `PayerRiskModel` ports.
