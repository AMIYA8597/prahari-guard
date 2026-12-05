# PRAHARI — Project Status (Layer 1 Backend)

- **Repository:** `d:\work\prahari-Guard`
- **Active Release Branch:** `phase/b13-delivery` (Release `v0.1.0`, Phases **B0–B13** implemented)
- **Last Verified:** `2026-12-05`

## Milestone Summary

| Phase | Scope | Status | Verification Summary |
| --- | --- | --- | --- |
| **B0–B2** | Repo scaffolding, architecture/ADR docs, 13 Supabase SQL migrations (48 tables + RLS + triggers + partitions), core crypto/clock/money/logging/errors | Complete | Verified in `docs/progress.md`; unit + property tests passing |
| **B3–B5** | JWT JWKS + HMAC API auth/RBAC/idempotency/GCRA rate limit, bank/customer/VPA ingestion + Faker seeder, memory/Redis(+Lua)/Postgres streaming feature stores | Complete | Verified in `docs/progress.md`; Redis/DB differential tests ready under Docker |
| **B6–B7** | Fast-path payment scoring (`POST /v1/payments/score`), Policy DSL compiler & shadow/maker-checker lifecycle, transactional outbox + `FOR UPDATE SKIP LOCKED` worker runtime + SSRF-safe webhooks | Complete | Unit, property & API tests passing; degraded-mode fallback verified |
| **B8–B9** | Mule monitor & optimistic-locked cases, RBI Draft SOP temporary debit-hold state machine (`PROPOSED` -> `ACTIVE` -> `CONTINUED_REPORTED` / `RELEASED`), 39 sandboxed `en`/`hi`/`bn` Jinja2 notices, deadline sweepers & MIS CSV/JSON | Complete | Unit, Hypothesis state machine (`T-SOP-13`), and API tests passing |
| **B10–B11** | Golden-hour S9.11 taint tracer (`HAIRCUT`/`FIFO`/`LIFO`), cross-bank complaints & tenant-scoped recommendations, bounded neighbourhood graph, consortium keyed-HMAC signals, `RELEASED_GENUINE` decay, and DSU cluster builder | Complete | Conservation & NetworkX differential property tests + API + stub-engine tests passing |
| **B12–B13** | Evidence bundles (`EV:<KIND>:<id>`), grounded AI draft citations (`422 unknown_evidence`), maker-checker STR & NCRP synthetic exports, hash-chained `verify-audit`, E2E multi-bank scenarios (`T-E2E-01..03`), `replay`/`archive` CLI, Schemathesis contract tests, `T-PAY-13` latency benchmark, Dockerfile, runbooks | Complete | Default unit/property/API/Schemathesis + E2E + Perf + Coverage gates + Bandit + pip-audit passing; live Docker/Supabase Postgres & Redis integration suites pending Docker Desktop elevation |

See [docs/progress.md](docs/progress.md) for per-phase reports and [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md) for current environmental and Layer 1 scope boundaries.
