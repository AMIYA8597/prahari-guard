# Prahari Backend — Layer Contracts (v1.0)

> Source: PRAHARI Layer 1 Backend Master Prompt Pack — Block S, Section S16.

## S16. Contracts for Layers 2–4

- **Layer 2 (AI/ML):**
  - Imports `prahari.domain.features` (single source of truth for feature definitions and `FEATURE_SCHEMA_VERSION`).
  - Implements `PayerRiskModel` / `MuleRiskModel` via an ONNX adapter: `predict(features: Mapping[str, float | int | bool | None]) -> RiskScore(score: float, reasons: list[ReasonContribution])`; must be pure, deterministic, < 10 ms p95 on CPU.
  - Registers models through `POST /v1/admin/models` with `feature_schema_version`, artifact SHA-256 and metrics; promotion flips champion; shadow models score asynchronously.
  - Batch mule scoring writes through `application.mule.upsert_scores` (or a dedicated admin endpoint) — never directly to tables.
  - The LLM investigator is a machine client with only `investigator:*` scopes, reads `evidence-bundle`, writes drafts; prompt-injection defences live in Layer 2/4.
- **Layer 3 (UI, Next.js):** consumes `docs/openapi.json` (generate a typed client); authenticates users with Supabase Auth and sends the JWT to the API; never talks to Postgres directly; uses `/v1/graph/...` for Cytoscape; polls or uses SSE added in a later ADR.
- **Layer 4 (Security):** threat model (STRIDE) over S3; ZAP baseline scan; expanded SAST; key-rotation runbooks and automation; OPRF identity matching; LLM red-teaming; incident-response runbook aligned with FREE-AI incident reporting.
