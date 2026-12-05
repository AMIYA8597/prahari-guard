# PRAHARI — Multi-Layer & Layer 1 Implementation Plan

Detailed layer breakdown matches [docs/PROJECT_BRIEF.md](docs/PROJECT_BRIEF.md) and [docs/progress.md](docs/progress.md).

## Layer 1 — FinTech Core Backend (Completed on Phases B0–B13)

1. **B0–B2 (Foundation & Database Schema):** Modular hexagonal architecture under `backend/src/prahari/`, 13 canonical Supabase SQL migrations in `supabase/migrations/`, core integer-paise money, injected `Clock`, UUIDv7, AES-256-GCM keyring, blind indexes, PII-redacting `structlog`, and hash-chain primitives.
2. **B3–B5 (Auth, Ingestion & Feature Stores):** Supabase JWT JWKS + HMAC signed API client authentication, RBAC matrix (`domain/authz.py`), GCRA rate limiting, atomic idempotency, customer/account/VPA ingestion + deterministic bank seeder, and tri-backend (`memory` / `redis`+Lua / `postgres`) Welford + FIFO dwell feature stores.
3. **B6–B7 (Real-Time Decisioning & Workers):** `BaselinePayerModel` + `BaselineMuleModel`, Policy DSL YAML compiler with maker-checker + simulation gate, transactional outbox relay, `FOR UPDATE SKIP LOCKED` queue runner, and SSRF-guarded webhook dispatch.
4. **B8–B9 (Cases & RBI Draft SOP Hold Engine):** Optimistic-locked cases, full SOP state machine (`domain/holds.py`), localized Jinja2 `SandboxedEnvironment` notices (`en`/`hi`/`bn`), IST deadline sweepers with `effective_at = deadline`, and SOP MIS/breach exports.
5. **B10–B11 (Money Trail & Consortium Hub):** S9.11 cross-bank taint engine (`HAIRCUT`, `FIFO`, `LIFO`), tenant-scoped recommendations, bounded graph neighbourhood API, privacy-preserving `net_id` signals, `prahari.consortium_lookup` RPC, and DSU clustering.
6. **B12–B13 (AI Boundary, Compliance Exports & Delivery):** Evidence-grounded draft verification, STR maker-checker + NCRP exports, `prahari verify-audit`, deterministic 3-bank E2E scenarios, Schemathesis contract suite, local `T-PAY-13` latency benchmark, multi-stage Dockerfile, CI workflow, runbooks, and threat model.

## Follow-On Roadmap (Layers 2–4 — Out of Layer 1 Scope)

- **Layer 2 (`ml/`):** Trained GNN / gradient-boosted ONNX champion-challenger scorers replacing/augmenting baseline YAML priors, and an external AI investigator service calling `/v1/investigator/cases/{id}/evidence-bundle` and `.../drafts`.
- **Layer 3 (`web/`):** Bank analyst, nodal officer, compliance officer, and consortium operator web console.
- **Layer 4 (Hardening):** Live host Supabase Postgres + Redis integration gate execution in CI/local Docker, Vault KMS/HSM envelope key management, and cloud deployment.
