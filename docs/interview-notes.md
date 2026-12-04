# PRAHARI — Interview Notes

> Living notes captured after each phase for engineering and fintech domain defence.

## Phase B0 — Repository bootstrap and engineering tooling
- Hexagonal modular monolith (`domain` / `ports` / `application` / `adapters` / `api`) paired with strict static gates (`ruff`, `mypy --strict`, `bandit`, `pip-audit`, `detect-secrets`).
- Banned-API ruff rules enforce `Clock` injection (`datetime.now()`/`time.time()` forbidden outside `core/clock.py`) so all time-bound RBI SOP transitions remain deterministically testable.
- Ten initial ADRs document key architectural trade-offs (monolith vs microservices, Supabase SQL migrations vs Alembic, SQLAlchemy Core vs ORM, Postgres outbox/queue, free-tier sweepers, integer paise, keyed HMAC vs OPRF).

## Phase B1 — Database schema, roles, RLS and partitions
- *(To be completed in B1)*

## Phase B2 — Core platform
- *(To be completed in B2)*

## Phase B3 — Authentication, authorisation, rate limiting, idempotency
- *(To be completed in B3)*

## Phase B4 — Ingestion APIs
- *(To be completed in B4)*

## Phase B5 — Online feature store
- *(To be completed in B5)*

## Phase B6 — Real-time scoring, policy engine, payment interventions
- *(To be completed in B6)*

## Phase B7 — Job queue, outbox relay, worker, scheduler
- *(To be completed in B7)*

## Phase B8 — Mule monitoring, alerts, cases
- *(To be completed in B8)*

## Phase B9 — SOP hold engine
- *(To be completed in B9)*

## Phase B10 — Complaints, golden-hour trace, recommendations, graph API
- *(To be completed in B10)*

## Phase B11 — Consortium hub
- *(To be completed in B11)*

## Phase B12 — Investigator backend, STR/NCRP exports, audit verification
- *(To be completed in B12)*

## Phase B13 — Demo scenarios, replay CLI, load test, Docker, deploy
- *(To be completed in B13)*
