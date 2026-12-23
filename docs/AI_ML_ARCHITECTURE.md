# PRAHARI — AI/ML Architecture & Part 1 Integration Design

> **Milestone 0 Deliverable** | Grounded in actual Part 1 codebase inspection (`backend/src/prahari/`, `supabase/migrations/`).

---

## 1. AI System Overview

PRAHARI's Layer 2 intelligence platform operates as three cooperating, strictly bounded paths integrated with the Part 1 modular-monolith backend:

```
┌─────────────────────────────────────────────────────────────────────────┐
│ Path A: Real-Time Payer APP Scam Scoring (< 100 ms target budget)       │
│  POST /v1/payments/score                                                │
│   -> FeatureStore.read_scoring_features() -> FeatureSchemaFs1 (fs-1)    │
│   -> PayerRiskProvider (LightGBM + Calibrator + SHAP top-3 reasons)     │
│   -> BeneficiaryRiskProvider (cached mule_scores + consortium + mobile) │
│   -> RiskFusionProvider (score normalization + status tracking)         │
│   -> Part 1 domain/policy.py (deterministic Policy DSL)                 │
└─────────────────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────────────────┐
│ Path B: Periodic Mule-Network Intelligence (Offline / Worker Batch)     │
│  Transactions + Accounts + Devices + Mobile Links (event-time cutoff)   │
│   -> Heterogeneous Graph Construction (PyTorch Geometric HeteroData)    │
│   -> Graph Statistics + GraphSAGE / GAT Node Embeddings                 │
│   -> Hybrid XGBoost Classifier + Probability Calibration                │
│   -> Graph Evidence Extraction                                          │
│   -> Part 1 CasesRepository.upsert_mule_evaluation() -> mule_scores     │
└─────────────────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────────────────┐
│ Path C: Evidence-Grounded AI Investigator (LangGraph + Scoped RAG)      │
│  Case Created / Analyst Trigger                                         │
│   -> Read-only tools (EvidenceBundle EV:<KIND>:<id>, Graph, Trace)      │
│   -> Scoped Regulatory & Policy RAG (drafts labelled as drafts)         │
│   -> LangGraph State Workflow + Prompt Injection Defences               │
│   -> Evidence-ID & Claim Grounding Validator                            │
│   -> Part 1 InvestigatorService.create_draft() -> DRAFT -> Human Review │
└─────────────────────────────────────────────────────────────────────────┘
```

### Critical Architectural Boundary

- **Real-time synchronous scoring (`Path A`) NEVER:** constructs or traverses the full transaction graph, runs GNN message passing, queries an LLM, or indexes RAG documents. It consumes precomputed beneficiary risk snapshots from `prahari.mule_scores` and `prahari.consortium_identifiers`.
- **ML never makes consequential decisions:** ML models produce calibrated probabilities, uncertainty/availability statuses, and bounded reason codes. `prahari.domain.policy.evaluate_policy` makes deterministic intervention decisions (`ALLOW`, `WARN`, `DELAY`, `TRUSTED_CONFIRM`, `HOLD_FOR_REVIEW`, `DECLINE`). Consequential actions (holds, freezes, STR/NCRP filings, notices) require human approval workflows in Part 1.

---

## 2. Part 1 Backend Inspection Findings

| Component | Actual Part 1 Implementation | Exact Symbols / Tables / Routes |
| --- | --- | --- |
| **Feature Schema** | `backend/src/prahari/domain/features/schema.py` | `FEATURE_SCHEMA_VERSION = "fs-1"`, `FeatureSchemaFs1` (23 fields), `MuleFeatureVector` (11 fields) |
| **Streaming Primitives** | `backend/src/prahari/domain/features/streaming.py` | `Welford`, `amount_z`, `compute_velocity_window`, `InflowQueue`, `update_dwell`, `weighted_median` |
| **Feature Store Port** | `backend/src/prahari/ports/feature_store.py` | `FeatureStore` (`read_scoring_features`, `record_payment_attempt`, `record_payment_executed`, `compute_mule_features`) |
| **Feature Adapters** | `backend/src/prahari/adapters/features/` | `InMemoryFeatureStore`, `RedisFeatureStore` (`features_v1.lua`), `PostgresFeatureStore`, `ResilientFeatureStore` |
| **Baseline Scoring** | `backend/src/prahari/domain/scoring.py` | `BaselinePayerModel`, `BaselineMuleModel`, `SessionSignals`, `ModelScoreResult`, `PayeeRiskFused`, `fuse_payee_risk` |
| **Policy Engine** | `backend/src/prahari/domain/policy.py` | `FACT_TYPES`, `compile_policy`, `evaluate_policy`, `CompiledPolicy`, `PolicyEvalResult` |
| **Scoring Service** | `backend/src/prahari/application/payments/scoring_service.py` | `PaymentScoringService.score_payment`, `ScoringConfigDeps` |
| **Mule Monitoring** | `backend/src/prahari/application/cases/service.py` | `MuleMonitorService.evaluate_account`, `CasesRepository.upsert_mule_evaluation` |
| **Model Registry** | `backend/src/prahari/api/v1/admin_models.py`, `ports/payments.py` | `ModelRecord`, `ModelKind` (`PAYER_APP`, `PAYEE_MULE`), `ModelFormat` (`BUILTIN`, `ONNX`), `ModelStatus` (`REGISTERED`, `SHADOW`, `CHAMPION`, `RETIRED`), `prahari.models`, `prahari.shadow_scores` |
| **Mule & Risk Tables** | `supabase/migrations/20261204152145_risk_consortium_mule.sql` | `prahari.mule_features`, `prahari.mule_scores`, `prahari.mobile_risk`, `prahari.revoked_mobiles`, `prahari.consortium_identifiers`, `prahari.consortium_clusters` |
| **Decision Persistence** | `supabase/migrations/20261204152140_decisions_policies_models.sql` | `prahari.payment_decisions` (immutable `feature_snapshot` trigger), `prahari.payment_events` (append-only) |
| **Investigator Backend** | `domain/investigator.py`, `ports/investigator.py`, `api/v1/investigator.py` | `EvidenceBundle`, `EvidenceItem`, `EV:<KIND>:<id>`, `DraftClaim`, `validate_draft_claims`, `prahari.ai_drafts`, `prahari.str_reports`, `prahari.ncrp_reports` |
| **Trace & Graph API** | `ports/trace.py`, `api/v1/trace.py` | `GET /v1/graph/accounts/{account_id}/neighbourhood`, `TraceRepository` |
| **Auth & Isolation** | `domain/authz.py`, `adapters/db/uow.py` | `Permission`, `Principal`, `tenant_tx` (RLS GUC `app.tenant_id`), `404` on cross-tenant |
| **Audit & Outbox** | `adapters/db/audit.py`, `workers/handlers/builtin.py` | SHA-256 hash-chained `prahari.audit_log`, `prahari.outbox` (`FOR UPDATE SKIP LOCKED`), `TOPIC_SUBSCRIBERS` |

---

## 3. Identified Integration Gaps (Part 1 -> Part 2)

1. **Formal AI Scoring & Fusion Ports:** Part 1 `ScoringConfigDeps` accepts only `BaselinePayerModel` directly, and `fuse_payee_risk` is a pure function with `NO_SIGNAL -> 0.0`. Part 2 needs typed `Protocol` contracts (`PayerRiskProvider`, `BeneficiaryRiskProvider`, `RiskFusionProvider`, `InvestigationProvider`) and explicit model health/availability statuses (`AVAILABLE`, `STALE`, `UNAVAILABLE`, `INVALID`, `FALLBACK_USED`) so failures never silently become `0.0` without recording fallback/degraded state.
2. **Trained Model Inference Adapter & ONNX Serving:** `ModelFormat.ONNX` exists in `domain/enums.py` and `prahari.models`, and `docs/layer-contracts.md` specifies `< 10 ms` CPU inference, but no ONNX/LightGBM inference loader, manifest checksum verifier, warm-up hook, or shadow-model execution wiring exists yet in `PaymentScoringService` or `MuleMonitorService`.
3. **Extended Offline/Graph Features vs Online `fs-1`:** `FeatureSchemaFs1` (23 fields) and `MuleFeatureVector` (11 fields) are canonical for Part 1's Postgres/Redis store. Part 2's ScamWorld/LightGBM/XGBoost+GNN pipelines require additional payer behavioural/sequence features and mule graph/pass-through features (`fs-2` / `mule-features-v2` in `ai/schemas/`) while maintaining **100% parity** on shared `fs-1` features and graceful fallback when `fs-1`-only inputs are supplied at online serving time.
4. **Shadow Scoring Persistence:** `CreateDecisionCommand.shadow_scores` exists in `ports/payments.py` and `prahari.shadow_scores` table exists in Postgres, but `PaymentScoringService` currently passes `shadow_scores=()`. Layer 2 inference should support scoring registered `SHADOW` models safely without blocking or failing the primary decision.
5. **Investigator AI Workflow:** Part 1 provides `GET /v1/investigator/cases/{id}/evidence-bundle` and `POST /v1/investigator/cases/{id}/drafts` (`validate_draft_claims`), but no LangGraph agent, read-only tool wrappers, regulatory RAG store, prompt-injection defence layer, or multilingual (`en`, `hi`, `bn`) claim-grounded drafting service exists yet.

---

## 4. Training vs. Inference Architecture

- **Offline Training & Experimentation (`ai/`):**
  - Independent `ai/` Python package (`ai/pyproject.toml`) using LightGBM, XGBoost, PyTorch, PyTorch Geometric, SHAP, scikit-learn, MLflow (local tracking in `mlruns/`), Evidently, LangGraph, and ONNX/onnxruntime.
  - Produces immutable, checksummed artifacts under `ai/artifacts/models/`, `ai/artifacts/calibrators/`, `ai/artifacts/encoders/`, and `ai/artifacts/manifests/`.
- **Online Inference Bridge (`ai/inference/` <-> `backend/src/prahari/`):**
  - The FastAPI backend **never imports training scripts**. It interacts solely through provider interfaces (`PayerRiskProvider`, `BeneficiaryRiskProvider`, `RiskFusionProvider`, `InvestigationProvider`) and validated model manifests + ONNX/serialized inference artifacts.
  - Budget allocation (objective, measured per stage): ~20 ms feature lookup, ~10 ms payer model + fusion inference, ~5 ms policy evaluation, < 100 ms total p95 end-to-end.

---

## 5. Failure Handling & Trade-offs

- **Model Unavailable / Corrupt / Checksum Mismatch / Schema Mismatch / Timeout:**
  - Never silently return `0.0` as `AVAILABLE`. Emit explicit status (`UNAVAILABLE`, `INVALID`, `STALE`, or `FALLBACK_USED`), fall back to the verified `BaselinePayerModel` / `BaselineMuleModel` if configured (recording `FALLBACK_USED` and `degraded` flag where applicable), and log structured error metadata + Prometheus counters.
- **SQLite/Local vs Postgres Snapshots:**
  - Training datasets (Parquet) and model binaries stay out of the free-tier Supabase Postgres database. Only `prahari.models` metadata, `prahari.mule_features`, `prahari.mule_scores`, `prahari.payment_decisions`, and `prahari.ai_drafts` are stored in Postgres.
- **CPU-First Design:**
  - All training and inference run locally on CPU (`Intel i5-9300H`, 4 cores / 8 threads) with bounded graph sizes and deterministic seeds; GPU is strictly optional.
